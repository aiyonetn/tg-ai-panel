"""Feature QA — §11 medya, §12 reply, §13 arama, §14 precheck, §15 indirme.

Kapsam:
- **Medya (§11):** `GET /v1/messages` grup mesajlarında `media.document`
  `duration/width/height` (Regular Show msg 256; Adventure Time videoları);
  `me`'de `.bin` / video-document mesajlarında null; küçük mp4 upload
  (`as=auto`, `reply_to_message_id` ile) sonucu `document` + `verification`
  medya alanları, `file_sha256` / `verification.local_sha256`, `GET /v1/jobs/{id}`
  ve `GET /v1/messages` tutarlılığı.
- **Reply (§12):** `POST /v1/messages` `reply_to_message_id` (mevcut `me` mesajına)
  → `result.reply_to`, `result.reply_to_message_id`, `me` listesinde `reply_to`;
  upload + reply (`verification.reply_to_ok`); geçersiz reply ID → job `failed`
  `MESSAGE_NOT_FOUND`, mesaj gönderilmez; `reply_to_message_id` doğrulaması 422.
- **Arama (§13):** global (`Regular Show`, `Sezon`), chat (`Sezon`), chat+topic
  (`Eileen` → msg 256), `me` (`TGAPI`), `limit=1`, `offset_id`, doğrulama 422,
  non-forum+topic 400 `NOT_A_FORUM`, auth 401 / Bearer 200.
- **Precheck (§14):** salt okunur grup taraması (msg 256 caption eşleşmesi; yanlış
  caption + farklı dosya → false); `me` hash defteri + caption/size/name; hash-only;
  aynı dosya farklı caption → hash/size/name; farklı dosya → false; `precheck:true`
  eşleşmede 409 `DUPLICATE_UPLOAD` (job/mesaj yok); `precheck:true` + dry_run → 202;
  doğrulama 422 / `FILE_NOT_FOUND` / `PATH_NOT_ALLOWED` / `NOT_A_FORUM`.
- **İndirme (§15):** `me` mevcut 2048 B `.bin` → 202 → done; dosya boyutu/sha256/
  `verification.size_ok`; ikinci indirme `ad (1).ext` soneki + ilk dosya korunur;
  `NO_MEDIA` (metin mesajı) ve `MESSAGE_NOT_FOUND`; idempotency replay 200 +
  conflict 409; `kind=download` listesi; `message_link` büyük video
  (`https://t.me/c/3930719892/256`) başlat + `downloading` sırasında cancel →
  `canceled`, `.part` temizlenir, hedef dosya oluşmaz; `LINK_INVALID`,
  `PATH_NOT_ALLOWED`, `DEST_INVALID`, `filename` 422, auth 401.

Kurallar: Gruplara mesaj GÖNDERİLMEZ (tüm grup erişimleri GET / precheck read-only);
silme yok; `a` hesabı yok; server başlatılmaz/durdurulmaz. `me`'ye yalnız 2 yeni
mesaj: (1) reply metni (`TGAPI FEAT <token> reply`, hedef mevcut 475), (2) küçük mp4
upload (`TGAPI FEAT <token> video auto`, `reply_to_message_id=475`). Download'lar
`/tmp/tgai_dl_<token>/` altına iner; fixture teardown'da `rm -rf` edilir.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from features_helpers import ACCOUNT, TARGET, assert_iso_datetime, run_dry_run_upload  # noqa: F401
from qa_helpers import assert_error, assert_ok, unique_id, wait_job

pytestmark = [pytest.mark.integration]

RS_CHAT = "-1003930719892"   # Regular Show (forum)
RS_TOPIC = 180               # 🎬 Sezon 07; top_message = 256
AT_CHAT = "-1004499591562"   # Adventure Time (forum)
NON_FORUM_CHAT = "-1004394009245"
HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------------------
# Hazırlık fixture'ları: uçlar canlı değilse skip (endpoint yoksa skip kuralı)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def phase1(api):
    """Faz 1 uçları canlı mı? `/v1/search` yoksa (eski sunucu) skip."""
    resp = api.get("/v1/search", params={"q": "Regular Show", "limit": 1})
    if resp.status_code == 404:
        pytest.skip("Faz 1 uçları (/v1/search, /v1/uploads/precheck, media/reply) henüz canlı değil (404)")
    assert resp.status_code == 200, f"Faz 1 probe (/v1/search) beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    body = resp.json()
    assert body.get("ok") is True and isinstance(body.get("data"), dict), f"/v1/search zarfı: {resp.text[:300]}"
    return True


@pytest.fixture(scope="session")
def precheck_live(api):
    """`POST /v1/uploads/precheck` canlı mı? Boş gövde 404 → skip; canlıda 422 beklenir."""
    resp = api.post("/v1/uploads/precheck", json={})
    if resp.status_code == 404:
        pytest.skip("Precheck ucu (/v1/uploads/precheck) henüz canlı değil (404)")
    assert resp.status_code == 422, f"precheck probe beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    return True


@pytest.fixture(scope="session")
def downloads_live(api):
    """`POST /v1/downloads` canlı mı? Boş gövde 404 → skip; canlıda 422 beklenir."""
    resp = api.post("/v1/downloads", json={})
    if resp.status_code == 404:
        pytest.skip("İndirme ucu (/v1/downloads) henüz canlı değil (404)")
    assert resp.status_code == 422, f"downloads probe beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    return True


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _messages(api, *, limit: int = 100, chat: str = TARGET, topic: int | None = None) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"chat": chat, "account": ACCOUNT, "limit": limit}
    if topic is not None:
        params["topic"] = topic
    data = assert_ok(api.get("/v1/messages", params=params))
    items = data.get("items") if isinstance(data, dict) else None
    assert isinstance(items, list), f"messages.items list değil: {data!r}"
    return items


def _msg_by_id(items: list[dict[str, Any]], message_id: int) -> dict[str, Any] | None:
    for item in items:
        if int(item.get("id", -1)) == int(message_id):
            return item
    return None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_iso(value: Any, field: str) -> None:
    assert isinstance(value, str) and value, f"{field} ISO zaman damgası değil: {value!r}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"{field} saat dilimi bilgisi içermiyor: {value!r}"


def _assert_media_fields(doc: dict[str, Any], *, expect_positive: bool, label: str) -> None:
    """`media.document` / upload `document` için §11 alanlarını doğrular."""
    for key in ("duration", "width", "height"):
        assert key in doc, f"{label}: document.{key} yok: {sorted(doc)}"
    if expect_positive:
        assert isinstance(doc["duration"], (int, float)) and not isinstance(doc["duration"], bool) and doc["duration"] > 0, (
            f"{label}: duration pozitif sayı olmalı: {doc['duration']!r}"
        )
        assert isinstance(doc["width"], int) and not isinstance(doc["width"], bool) and doc["width"] > 0, (
            f"{label}: width pozitif int olmalı: {doc['width']!r}"
        )
        assert isinstance(doc["height"], int) and not isinstance(doc["height"], bool) and doc["height"] > 0, (
            f"{label}: height pozitif int olmalı: {doc['height']!r}"
        )
    else:
        assert doc["duration"] is None, f"{label}: duration null olmalı: {doc['duration']!r}"
        assert doc["width"] is None, f"{label}: width null olmalı: {doc['width']!r}"
        assert doc["height"] is None, f"{label}: height null olmalı: {doc['height']!r}"


def _assert_search_item(item: dict[str, Any]) -> None:
    """`GET /v1/search` öğesi: `{chat:{id,title,type,username?}, message: MessageItem}`."""
    assert isinstance(item, dict), f"search öğesi dict değil: {item!r}"
    chat = item.get("chat")
    message = item.get("message")
    assert isinstance(chat, dict), f"search öğesi chat dict değil: {item!r}"
    assert isinstance(message, dict), f"search öğesi message dict değil: {item!r}"
    assert isinstance(chat.get("id"), int) and not isinstance(chat.get("id"), bool), f"chat.id: {chat.get('id')!r}"
    assert isinstance(chat.get("title"), str) and chat["title"], f"chat.title: {chat.get('title')!r}"
    assert isinstance(chat.get("type"), str) and chat["type"], f"chat.type: {chat.get('type')!r}"
    assert "username" in chat and (chat["username"] is None or isinstance(chat["username"], str)), (
        f"chat.username: {chat.get('username')!r}"
    )
    for key in ("id", "date", "sender_id", "text", "reply_to", "media"):
        assert key in message, f"search message.{key} yok: {sorted(message)}"
    assert isinstance(message["id"], int) and not isinstance(message["id"], bool) and message["id"] > 0
    _assert_iso(message["date"], "search.message.date")
    assert message["text"] is None or isinstance(message["text"], str), f"message.text: {message['text']!r}"
    assert message["media"] is None or isinstance(message["media"], dict), f"message.media: {message['media']!r}"


def _find_bin_message(api) -> dict[str, Any]:
    """`me`'deki mevcut 2048 B `.bin` belge mesajı (444–479 aralığı; ör. 475)."""
    items = _messages(api, limit=100)

    def is_bin(m: dict[str, Any]) -> bool:
        media = m.get("media") or {}
        doc = media.get("document") if isinstance(media, dict) else None
        return isinstance(doc, dict) and doc.get("size") == 2048 and str(doc.get("name") or "").endswith(".bin")

    candidates = [m for m in items if 444 <= int(m["id"]) <= 479 and is_bin(m)]
    if not candidates:
        candidates = [m for m in items if is_bin(m)]
    assert candidates, "me'de 2048 B .bin belge mesajı bulunamadı (444–479 aralığı bekleniyordu)"
    return max(candidates, key=lambda m: int(m["id"]))


def _find_text_message(api) -> dict[str, Any]:
    """`me`'deki en yeni salt metin mesajı (medya yok; `NO_MEDIA` indirme testi için)."""
    items = _messages(api, limit=100)

    def is_text(m: dict[str, Any]) -> bool:
        media = m.get("media") or {}
        doc = media.get("document") if isinstance(media, dict) else None
        typ = media.get("type") if isinstance(media, dict) else None
        return doc is None and typ is None and bool((m.get("text") or "").strip())

    candidates = [m for m in items if is_text(m)]
    assert candidates, "me'de medyasız metin mesajı bulunamadı"
    return max(candidates, key=lambda m: int(m["id"]))


# ---------------------------------------------------------------------------
# `me`'ye yapılacak 2 yeni mesaj (fixture'lar session-scoped; her biri 1 kez)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def bin_message(api, phase1):
    return _find_bin_message(api)


@pytest.fixture(scope="session")
def reply_target(bin_message) -> int:
    return int(bin_message["id"])


@pytest.fixture(scope="session")
def sent_reply(api, phase1, reply_target, run_token):
    """1 yeni `me` mesajı: `POST /v1/messages` mevcut `me` mesajına reply.

    Aynı `run_token` ile tekrar koşuda (ör. rapor koşusu) mesaj yeniden gönderilmez:
    `me`'de aynı metin + reply_to ile mevcut mesaj ve `done` job'ı yeniden kullanılır
    (mesaj bütçesi korunur; ilk canlı gönderim ilk koşuda yapılmıştır).
    """
    text = f"TGAPI FEAT {run_token} reply"
    existing = [m for m in _messages(api, limit=100) if m.get("text") == text]
    if existing:
        msg = max(existing, key=lambda m: int(m["id"]))
        jobs = assert_ok(api.get("/v1/jobs", params={"kind": "send_message", "account": ACCOUNT, "limit": 100}))
        cands = [
            j
            for j in jobs["items"]
            if (j.get("request") or {}).get("text") == text
            and (j.get("request") or {}).get("reply_to_message_id") == reply_target
            and j.get("status") == "done"
            and int((j.get("result") or {}).get("message_id") or 0) == int(msg["id"])
        ]
        assert cands, f"mevcut reply mesajı {msg['id']} için done job bulunamadı (mesaj bütçesi: yeniden gönderim yok)"
        job = max(cands, key=lambda j: str(j.get("finished_at") or ""))
        final = wait_job(api, job["id"], timeout=30)
        return {"job": job, "final": final, "text": text, "target": reply_target, "reused": True}
    body = {"account": ACCOUNT, "target": TARGET, "text": text, "reply_to_message_id": reply_target}
    resp = api.post("/v1/messages", json=body)
    job = assert_ok(resp, statuses=(202,))
    final = wait_job(api, job["id"], timeout=90)
    return {"job": job, "final": final, "text": text, "target": reply_target, "reused": False}


@pytest.fixture(scope="session")
def uploaded_video(api, phase1, reply_target, run_token, make_mp4, tmp_dir):
    """1 yeni `me` mesajı: küçük mp4, `as=auto`, `reply_to_message_id=<mevcut .bin>`."""
    mp4 = make_mp4(f"feat_{run_token}_clip.mp4")
    if mp4 is None:
        pytest.skip("ffmpeg yok; küçük geçerli mp4 üretilemedi")
    caption = f"TGAPI FEAT {run_token} video auto"
    sha = _sha256_file(mp4)
    # Aynı `run_token` ile tekrar koşuda mesaj yeniden gönderilmez: aynı caption + dosya
    # (ad/boyut/sha256) + reply_to ile mevcut mesaj ve `done` job'ı yeniden kullanılır.
    existing = [
        m
        for m in _messages(api, limit=100)
        if m.get("text") == caption
        and int((m.get("media") or {}).get("document", {}).get("size") or 0) == mp4.stat().st_size
        and ((m.get("reply_to") or {}).get("reply_to_msg_id") == reply_target)
    ]
    if existing:
        msg = max(existing, key=lambda m: int(m["id"]))
        jobs = assert_ok(api.get("/v1/jobs", params={"kind": "upload", "account": ACCOUNT, "limit": 100}))
        cands = [
            j
            for j in jobs["items"]
            if (j.get("request") or {}).get("file_path") == str(mp4)
            and (j.get("request") or {}).get("caption") == caption
            and (j.get("request") or {}).get("target") == TARGET
            and (j.get("request") or {}).get("reply_to_message_id") == reply_target
            and j.get("status") == "done"
            and int((j.get("result") or {}).get("message_id") or 0) == int(msg["id"])
            and (j.get("result") or {}).get("file_sha256") == sha
        ]
        assert cands, (
            f"mevcut mp4 mesajı {msg['id']} için uygun done upload job bulunamadı "
            f"(mesaj bütçesi: yeniden gönderim yok; sha={sha})"
        )
        job = max(cands, key=lambda j: str(j.get("finished_at") or ""))
        final = wait_job(api, job["id"], timeout=30)
        return {
            "job": job,
            "final": final,
            "path": mp4,
            "caption": caption,
            "sha256": sha,
            "size": mp4.stat().st_size,
            "reply_target": reply_target,
            "reused": True,
        }
    body = {
        "account": ACCOUNT,
        "file_path": str(mp4),
        "target": TARGET,
        "caption": caption,
        "as": "auto",
        "reply_to_message_id": reply_target,
    }
    resp = api.post("/v1/uploads", json=body)
    job = assert_ok(resp, statuses=(202,))
    assert job.get("kind") == "upload", f"upload job.kind: {job.get('kind')!r}"
    final = wait_job(api, job["id"], timeout=120)
    return {
        "job": job,
        "final": final,
        "path": mp4,
        "caption": caption,
        "sha256": _sha256_file(mp4),
        "size": mp4.stat().st_size,
        "reply_target": reply_target,
    }


@pytest.fixture(scope="session")
def other_file(tmp_dir) -> Path:
    """`me`'ye hiç yüklenmemiş, farklı ad/boyut/içerikli küçük dosya (precheck false testi)."""
    path = tmp_dir / "feat_other_1234.bin"
    path.write_bytes((b"TGAPI FEAT other file 1234 - farkli icerik\n" * 40)[:1234])
    assert path.stat().st_size == 1234
    return path


@pytest.fixture(scope="session")
def dl_dir(run_token):
    """İndirme hedef dizini: `/tmp/tgai_dl_<token>/`; test sonunda rm -rf (yalnız kendi dizinimiz)."""
    path = Path("/tmp") / f"tgai_dl_{run_token}"
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def dl_first(api, downloads_live, dl_dir, bin_message):
    """İlk indirme: `me`'deki 2048 B `.bin` → `/tmp/tgai_dl_<token>/`."""
    mid = int(bin_message["id"])
    doc = (bin_message.get("media") or {}).get("document") or {}
    body = {"account": ACCOUNT, "chat": "me", "message_id": mid, "dest_dir": str(dl_dir)}
    resp = api.post("/v1/downloads", json=body)
    job = assert_ok(resp, statuses=(202,))
    assert job.get("kind") == "download", f"download job.kind: {job.get('kind')!r}"
    assert job.get("status") in ("queued", "running", "downloading"), f"yeni download job status: {job.get('status')!r}"
    final = wait_job(api, job["id"], timeout=120)
    return {
        "job": job,
        "final": final,
        "result": final.get("result"),
        "message_id": mid,
        "expected_size": int(doc.get("size") or 0),
        "doc_name": doc.get("name"),
    }


# ===========================================================================
# §12 — Reply
# ===========================================================================
@pytest.mark.parametrize("bad", [0, -1, "abc", 1.5])
def test_reply_validation_invalid_reply_to_message_id_422(api, phase1, bad):
    """`reply_to_message_id` >= 1 olmalı; 0/-1/abc/1.5 → 422 `VALIDATION_ERROR` (job yok)."""
    resp = api.post(
        "/v1/messages",
        json={"account": ACCOUNT, "target": TARGET, "text": "TGAPI FEAT validation", "reply_to_message_id": bad},
    )
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_reply_text_to_existing_message(api, phase1, sent_reply, reply_target):
    """`POST /v1/messages` reply → done; `result.reply_to` + `reply_to_message_id` echo; `me` listesinde reply_to."""
    job, final, text = sent_reply["job"], sent_reply["final"], sent_reply["text"]
    assert job.get("kind") == "send_message" and job.get("account") == ACCOUNT
    assert job.get("request", {}).get("reply_to_message_id") == reply_target, (
        f"job.request.reply_to_message_id: {job.get('request', {}).get('reply_to_message_id')!r} != {reply_target}"
    )
    assert final.get("status") == "done", f"reply job done olmadı: {final.get('status')} error={final.get('error')!r}"
    assert final.get("error") is None, f"done reply job'da error: {final.get('error')!r}"
    result = final.get("result")
    assert isinstance(result, dict), f"reply result dict değil: {result!r}"
    for key in ("message_id", "chat_id", "topic", "date", "reply_to", "reply_to_message_id"):
        assert key in result, f"send_message result'ta {key} yok: {result!r}"
    assert isinstance(result["message_id"], int) and not isinstance(result["message_id"], bool) and result["message_id"] > 0
    assert isinstance(result["chat_id"], int) and not isinstance(result["chat_id"], bool)
    assert result["topic"] is None, f"result.topic: {result['topic']!r}"
    _assert_iso(result["date"], "result.date")
    rt = result["reply_to"]
    assert isinstance(rt, dict), f"result.reply_to dict değil: {rt!r}"
    assert rt.get("reply_to_msg_id") == reply_target, (
        f"result.reply_to.reply_to_msg_id {rt.get('reply_to_msg_id')!r} != hedef {reply_target}"
    )
    assert rt.get("reply_to_top_id") in (None, reply_target), f"result.reply_to.reply_to_top_id: {rt.get('reply_to_top_id')!r}"
    assert result["reply_to_message_id"] == reply_target, (
        f"result.reply_to_message_id echo: {result.get('reply_to_message_id')!r} != {reply_target}"
    )
    # `GET /v1/messages?chat=me&limit=3`: reply mesajı en yeni 3 içinde olmalı.
    top3 = _messages(api, limit=3)
    assert any(int(m["id"]) == int(result["message_id"]) for m in top3), (
        f"reply mesajı (id={result['message_id']}) `me` son 3 mesajında yok: {[m['id'] for m in top3]}"
    )
    all_items = _messages(api, limit=100)
    msg = _msg_by_id(all_items, result["message_id"])
    assert msg is not None, f"reply mesajı (id={result['message_id']}) me listesinde yok"
    assert msg["text"] == text, f"reply mesaj metni: {msg['text']!r} != {text!r}"
    mrt = msg.get("reply_to")
    assert isinstance(mrt, dict), f"mesaj.reply_to dict değil: {mrt!r}"
    assert mrt.get("reply_to_msg_id") == reply_target, f"mesaj.reply_to: {mrt!r} hedef {reply_target} değil"


def test_reply_invalid_message_id_job_failed_no_message(api, phase1, run_token):
    """Geçersiz `reply_to_message_id` → job `failed` `MESSAGE_NOT_FOUND`, `me`'ye mesaj gitmez."""
    token = f"TGAPI FEAT {run_token} bad-reply"
    resp = api.post(
        "/v1/messages",
        json={"account": ACCOUNT, "target": TARGET, "text": token, "reply_to_message_id": 999999999},
    )
    job = assert_ok(resp, statuses=(202,))
    assert job.get("kind") == "send_message"
    final = wait_job(api, job["id"], timeout=90)
    assert final.get("status") == "failed", (
        f"geçersiz reply job'ı failed olmalı: {final.get('status')} error={final.get('error')!r} result={final.get('result')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict), f"failed job error dict değil: {err!r}"
    assert err.get("code") in ("MESSAGE_NOT_FOUND", "NOT_FOUND", "TARGET_INVALID"), f"error.code: {err.get('code')!r}"
    assert err.get("retryable") is False, f"geçersiz reply retryable=false olmalı: {err!r}"
    assert final.get("result") is None, f"failed job'da result null olmalı: {final.get('result')!r}"
    recent = _messages(api, limit=30)
    sent = [m for m in recent if token in (m.get("text") or "")]
    assert not sent, f"failed reply job'a rağmen mesaj gönderilmiş: {[(m['id'], m['text']) for m in sent]!r}"


# ===========================================================================
# §11 — Medya meta verisi
# ===========================================================================
def test_media_group_regular_show_msg256(api, phase1):
    """Regular Show topic 180 msg 256: video doc `duration` float>0, `width`/`height` int>0."""
    data = assert_ok(api.get("/v1/messages", params={"chat": RS_CHAT, "topic": RS_TOPIC, "account": ACCOUNT, "limit": 1}))
    items = data.get("items") if isinstance(data, dict) else None
    assert isinstance(items, list) and len(items) == 1, f"topic 180 limit=1: {data!r}"
    msg = items[0]
    assert msg["id"] == 256, f"topic 180 son mesajı 256 olmalı: {msg['id']}"
    media = msg.get("media")
    assert isinstance(media, dict) and media.get("type") == "video", f"msg 256 media: {media!r}"
    doc = media.get("document")
    assert isinstance(doc, dict), f"msg 256 document: {doc!r}"
    for key in ("id", "size", "name", "mime", "mime_type", "duration", "width", "height"):
        assert key in doc, f"msg 256 document.{key} yok: {sorted(doc)}"
    assert doc["name"] == "temp_S07E14.mp4", f"document.name: {doc['name']!r}"
    assert doc["size"] == 130249653, f"document.size: {doc['size']!r}"
    assert doc["mime"] == "video/mp4", f"document.mime: {doc['mime']!r}"
    _assert_media_fields(doc, expect_positive=True, label="msg 256")
    assert doc.get("has_video_attribute") is True, f"msg 256 has_video_attribute: {doc.get('has_video_attribute')!r}"
    # Ham DocumentAttributeVideo değerleriyle makul aralık (canlı: 677.0 / 1600 / 900).
    assert 600 <= float(doc["duration"]) <= 750, f"msg 256 duration beklenmedik: {doc['duration']!r}"
    assert (doc["width"], doc["height"]) == (1600, 900), f"msg 256 çözünürlük: {doc['width']}x{doc['height']}"


def test_media_group_adventure_time(api, phase1):
    """Adventure Time listesindeki video mesajları (ör. 315): medya meta alanları dolu."""
    data = assert_ok(api.get("/v1/messages", params={"chat": AT_CHAT, "account": ACCOUNT, "limit": 10}))
    items = data.get("items") if isinstance(data, dict) else None
    assert isinstance(items, list) and items, f"Adventure Time listesi: {data!r}"
    by_id = {int(m["id"]): m for m in items}
    assert 315 in by_id, f"Adventure Time listesinde 315 yok: {sorted(by_id)}"
    videos = [m for m in items if isinstance(m.get("media"), dict) and m["media"].get("type") == "video"]
    assert videos, "Adventure Time listesinde video mesajı yok"
    for msg in videos:
        doc = msg["media"].get("document")
        assert isinstance(doc, dict), f"msg {msg['id']} document: {doc!r}"
        for key in ("duration", "width", "height", "has_video_attribute"):
            assert key in doc, f"msg {msg['id']} document.{key} yok: {sorted(doc)}"
        assert doc.get("has_video_attribute") is True, f"msg {msg['id']} has_video_attribute: {doc.get('has_video_attribute')!r}"
        _assert_media_fields(doc, expect_positive=True, label=f"msg {msg['id']}")
    doc315 = by_id[315]["media"]["document"]
    assert str(doc315.get("name", "")).startswith("Adventure_Time_2008_S00E14"), f"msg 315 name: {doc315.get('name')!r}"
    assert doc315["size"] == 110290793, f"msg 315 size: {doc315['size']!r}"


def test_media_existing_me_messages_non_video_null(api, phase1):
    """`me`'deki `.bin` ve video-document (`as=document`) mesajlarında duration/width/height null."""
    items = _messages(api, limit=100)
    bins = [
        m
        for m in items
        if isinstance(m.get("media"), dict)
        and isinstance((m["media"] or {}).get("document"), dict)
        and str((m["media"]["document"] or {}).get("name") or "").endswith(".bin")
    ]
    assert bins, "me listesinde .bin belge mesajı yok"
    for msg in bins:
        doc = msg["media"]["document"]
        _assert_media_fields(doc, expect_positive=False, label=f"me msg {msg['id']} (.bin)")
        assert doc.get("has_video_attribute") is False, f"me msg {msg['id']} .bin has_video_attribute: {doc.get('has_video_attribute')!r}"
        assert isinstance(doc.get("size"), int) and doc["size"] > 0 and doc["name"].endswith(".bin")
    mp4_docs = [
        m
        for m in items
        if isinstance(m.get("media"), dict)
        and m["media"].get("type") == "document"
        and isinstance((m["media"] or {}).get("document"), dict)
        and str((m["media"]["document"] or {}).get("name") or "").endswith(".mp4")
    ]
    assert mp4_docs, "me listesinde video-document (as=document) mesajı yok"
    for msg in mp4_docs:
        doc = msg["media"]["document"]
        assert doc.get("has_video_attribute") is False, f"me msg {msg['id']} video-document has_video_attribute false olmalı: {doc.get('has_video_attribute')!r}"
        _assert_media_fields(doc, expect_positive=False, label=f"me msg {msg['id']} (video-document)")


def test_upload_video_result_media_meta_and_sha256(api, uploaded_video):
    """Küçük mp4 upload (`as=auto`): result.document + verification medya alanları, file_sha256, job GET, mesaj listesi."""
    job, final = uploaded_video["job"], uploaded_video["final"]
    mp4, size, sha, caption = uploaded_video["path"], uploaded_video["size"], uploaded_video["sha256"], uploaded_video["caption"]
    assert final.get("status") == "done", f"mp4 upload done olmadı: {final.get('status')} error={final.get('error')!r}"
    assert final.get("error") is None, f"done mp4 upload'da error: {final.get('error')!r}"
    result = final.get("result")
    assert isinstance(result, dict), f"upload result dict değil: {result!r}"
    for key in (
        "message_id",
        "chat_id",
        "topic",
        "document",
        "local_size",
        "verification",
        "file_sha256",
        "upload_seconds",
        "send_seconds",
        "total_seconds",
        "avg_mb_s",
        "flood_waits",
        "retries",
    ):
        assert key in result, f"upload result'ta {key} yok: {sorted(result)}"
    assert result["topic"] is None, f"topic verilmedi ama topic={result['topic']!r}"
    assert (result.get("dry_run") or False) is False, f"gerçek upload'da dry_run: {result.get('dry_run')!r}"
    assert result["local_size"] == size, f"local_size {result['local_size']!r} != {size}"

    # document: mevcut alanlar + §11 medya alanları
    doc = result["document"]
    assert isinstance(doc, dict), f"result.document: {doc!r}"
    for key in ("id", "size", "mime_type", "name", "has_video_attribute", "has_thumbnail", "duration", "width", "height"):
        assert key in doc, f"result.document.{key} yok: {sorted(doc)}"
    assert doc["id"] not in (None, 0, ""), f"document.id: {doc['id']!r}"
    assert doc["size"] == size, f"document.size {doc['size']!r} != {size}"
    assert doc["name"] == mp4.name, f"document.name {doc['name']!r} != {mp4.name!r}"
    assert isinstance(doc["mime_type"], str) and doc["mime_type"], f"document.mime_type: {doc['mime_type']!r}"
    assert doc["has_video_attribute"] is True, f"as=auto mp4 video attribute beklenirken false: {doc!r}"
    _assert_media_fields(doc, expect_positive=True, label="upload video")
    assert (doc["width"], doc["height"]) == (160, 120), f"video çözünürlüğü 160x120 beklenirken: {doc['width']}x{doc['height']}"
    assert abs(float(doc["duration"]) - 1.0) <= 0.5, f"video süresi ~1.0 sn beklenirken: {doc['duration']!r}"

    # file_sha256 + verification
    assert isinstance(result["file_sha256"], str) and HEX64.match(result["file_sha256"]), (
        f"file_sha256 64 hex değil: {result['file_sha256']!r}"
    )
    assert result["file_sha256"] == sha, f"file_sha256 yerel dosya sha256'sı değil: {result['file_sha256']!r} != {sha}"
    ver = result["verification"]
    assert isinstance(ver, dict), f"verification: {ver!r}"
    for key in ("size_ok", "remote_size", "topic_ok", "reply_to", "duration", "width", "height", "local_sha256", "reply_to_ok"):
        assert key in ver, f"verification.{key} yok: {sorted(ver)}"
    assert ver["size_ok"] is True, f"verification.size_ok: {ver['size_ok']!r}"
    assert ver["remote_size"] == size, f"verification.remote_size: {ver['remote_size']!r} != {size}"
    assert ver["topic_ok"] is None, f"topic yokken verification.topic_ok null olmalı: {ver['topic_ok']!r}"
    assert ver["local_sha256"] == sha, f"verification.local_sha256: {ver['local_sha256']!r} != {sha}"
    assert ver["local_sha256"] == result["file_sha256"], "local_sha256 != file_sha256"
    _assert_media_fields({"duration": ver["duration"], "width": ver["width"], "height": ver["height"]}, expect_positive=True, label="verification")
    assert (ver["width"], ver["height"]) == (doc["width"], doc["height"]), (
        f"verification width/height {ver['width']}x{ver['height']} != document {doc['width']}x{doc['height']}"
    )
    assert abs(float(ver["duration"]) - float(doc["duration"])) <= 0.05, (
        f"verification.duration {ver['duration']!r} != document.duration {doc['duration']!r}"
    )

    # GET /v1/jobs/{id}: aynı medya alanları + sha
    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done", f"GET job status: {live.get('status')!r}"
    lr = live.get("result")
    assert isinstance(lr, dict), f"GET job result: {lr!r}"
    for key in ("document", "verification", "file_sha256", "message_id", "local_size"):
        assert lr[key] == result[key], f"GET job result.{key} wait sonucuyla aynı değil"
    assert lr["document"]["duration"] == doc["duration"] and lr["document"]["width"] == doc["width"] and lr["document"]["height"] == doc["height"]
    assert lr["verification"]["duration"] == ver["duration"] and lr["verification"]["width"] == ver["width"] and lr["verification"]["height"] == ver["height"]

    # GET /v1/messages: mesaj aynı document medya alanlarını taşır
    items = _messages(api, limit=100)
    msg = _msg_by_id(items, result["message_id"])
    assert msg is not None, f"upload mesajı (id={result['message_id']}) me listesinde yok"
    assert msg["text"] == caption, f"upload mesaj caption: {msg['text']!r} != {caption!r}"
    media = msg.get("media")
    assert isinstance(media, dict) and media.get("type") == "video", f"upload mesaj media: {media!r}"
    mdoc = media.get("document")
    assert isinstance(mdoc, dict), f"upload mesaj document: {mdoc!r}"
    assert mdoc["duration"] == doc["duration"], f"mesaj document.duration {mdoc['duration']!r} != upload {doc['duration']!r}"
    assert mdoc["width"] == doc["width"] and mdoc["height"] == doc["height"]
    assert mdoc["name"] == mp4.name and mdoc["size"] == size and mdoc["has_video_attribute"] is True


def test_upload_video_reply_fields(api, uploaded_video, reply_target):
    """Upload + reply: `result.reply_to`, `reply_to_message_id`, `verification.reply_to_ok=true`, mesaj listesinde reply_to."""
    result = uploaded_video["final"].get("result")
    assert isinstance(result, dict), f"upload result: {result!r}"
    assert result.get("reply_to_message_id") == reply_target, (
        f"result.reply_to_message_id echo: {result.get('reply_to_message_id')!r} != {reply_target}"
    )
    rt = result.get("reply_to")
    assert isinstance(rt, dict), f"result.reply_to dict değil: {rt!r}"
    assert rt.get("reply_to_msg_id") == reply_target, f"result.reply_to.reply_to_msg_id: {rt.get('reply_to_msg_id')!r} != {reply_target}"
    ver = result["verification"]
    vrt = ver.get("reply_to")
    assert isinstance(vrt, dict), f"verification.reply_to dict değil: {vrt!r}"
    assert vrt.get("reply_to_msg_id") == reply_target, f"verification.reply_to: {vrt!r}"
    assert ver.get("reply_to_ok") is True, f"verification.reply_to_ok true olmalı: {ver.get('reply_to_ok')!r}"
    items = _messages(api, limit=100)
    msg = _msg_by_id(items, result["message_id"])
    assert msg is not None, f"upload mesajı (id={result['message_id']}) me listesinde yok"
    mrt = msg.get("reply_to")
    assert isinstance(mrt, dict), f"upload mesajı.reply_to dict değil: {mrt!r}"
    assert mrt.get("reply_to_msg_id") == reply_target, f"upload mesajı.reply_to: {mrt!r} hedef {reply_target} değil"


# ===========================================================================
# §13 — Arama
# ===========================================================================
def test_search_global_regular_show(api, phase1):
    """Global `q=Regular Show` limit 5: 200, scope.global=true, chat+message şekli, en fazla 5 öğe."""
    data = assert_ok(api.get("/v1/search", params={"q": "Regular Show", "limit": 5, "account": ACCOUNT}))
    assert data.get("query") == "Regular Show", f"query: {data.get('query')!r}"
    scope = data.get("scope")
    assert isinstance(scope, dict), f"scope: {scope!r}"
    assert scope.get("global") is True, f"scope.global: {scope.get('global')!r}"
    assert scope.get("chat") is None and scope.get("topic") is None, f"global scope chat/topic null olmalı: {scope!r}"
    items = data.get("items")
    assert isinstance(items, list), f"items: {items!r}"
    assert 1 <= len(items) <= 5, f"limit=5 ile 1..5 öğe beklendi: {len(items)}"
    assert data.get("count") == len(items), f"count ({data.get('count')}) != len(items) ({len(items)})"
    for item in items:
        _assert_search_item(item)
    assert any("regular show" in (it["message"].get("text") or "").lower() for it in items), (
        "global 'Regular Show' sonuçlarında metinde 'Regular Show' geçen öğe yok"
    )


def test_search_global_sezon(api, phase1):
    """Global `q=Sezon` limit 3: 200, scope.global=true, en az bir sonuç metni 'Sezon' içerir."""
    data = assert_ok(api.get("/v1/search", params={"q": "Sezon", "limit": 3, "account": ACCOUNT}))
    assert data.get("query") == "Sezon"
    scope = data.get("scope") or {}
    assert scope.get("global") is True and scope.get("chat") is None and scope.get("topic") is None, f"scope: {scope!r}"
    items = data.get("items")
    assert isinstance(items, list), f"items: {items!r}"
    assert 1 <= len(items) <= 3, f"q=Sezon global en az 1 sonuç beklenir: {len(items)}"
    assert data.get("count") == len(items)
    for item in items:
        _assert_search_item(item)
    assert any("sezon" in (it["message"].get("text") or "").lower() for it in items), (
        "global 'Sezon' sonuçlarında metinde 'Sezon' geçen öğe yok"
    )


def test_search_chat_topic_eileen(api, phase1):
    """`chat=-1003930719892&topic=180&q=Eileen` → 200, msg 256; scope.chat forum + scope.topic=180."""
    data = assert_ok(
        api.get("/v1/search", params={"q": "Eileen", "chat": RS_CHAT, "topic": RS_TOPIC, "limit": 10, "account": ACCOUNT})
    )
    assert data.get("query") == "Eileen"
    scope = data.get("scope") or {}
    assert scope.get("global") is False, f"scope.global: {scope.get('global')!r}"
    chat = scope.get("chat") or {}
    assert chat.get("id") == int(RS_CHAT), f"scope.chat.id: {chat.get('id')!r}"
    assert chat.get("is_forum") is True, f"scope.chat.is_forum: {chat.get('is_forum')!r}"
    assert scope.get("topic") == RS_TOPIC, f"scope.topic: {scope.get('topic')!r}"
    items = data.get("items")
    assert isinstance(items, list) and items, f"topic 180 'Eileen' sonucu boş: {data!r}"
    assert data.get("count") == len(items)
    for item in items:
        _assert_search_item(item)
        assert item["chat"]["id"] == int(RS_CHAT), f"chat aramasında chat.id: {item['chat']['id']!r}"
    hits = [it for it in items if it["message"]["id"] == 256]
    assert len(hits) == 1, f"topic 180 'Eileen' aramasında msg 256 yok: {[it['message']['id'] for it in items]}"
    assert "eileen" in (hits[0]["message"]["text"] or "").lower()


def test_search_chat_sezon(api, phase1):
    """`chat=-1003930719892&q=Sezon` → 200, scope.global=false, scope.chat forum, topic null; sonuçlar o sohbetten."""
    data = assert_ok(api.get("/v1/search", params={"q": "Sezon", "chat": RS_CHAT, "limit": 5, "account": ACCOUNT}))
    scope = data.get("scope") or {}
    assert scope.get("global") is False, f"scope.global: {scope.get('global')!r}"
    chat = scope.get("chat") or {}
    assert chat.get("id") == int(RS_CHAT), f"scope.chat.id: {chat.get('id')!r}"
    assert chat.get("is_forum") is True, f"scope.chat.is_forum: {chat.get('is_forum')!r}"
    assert scope.get("topic") is None, f"topic verilmedi; scope.topic null olmalı: {scope.get('topic')!r}"
    items = data.get("items")
    assert isinstance(items, list) and items, f"chat 'Sezon' sonucu boş: {data!r}"
    assert data.get("count") == len(items)
    for item in items:
        _assert_search_item(item)
        assert item["chat"]["id"] == int(RS_CHAT), f"chat aramasında chat.id: {item['chat']['id']!r}"
    assert any("sezon" in (it["message"].get("text") or "").lower() for it in items), (
        "chat 'Sezon' sonuçlarında metinde 'Sezon' geçen öğe yok"
    )


def test_search_me_tgapi_and_offset_id(api, phase1):
    """`chat=me&q=TGAPI`: salt okunur; `offset_id` sonraki sayfa daha eski ID'ler döner, çakışma yok."""
    page1 = assert_ok(
        api.get("/v1/search", params={"q": "TGAPI", "chat": "me", "limit": 3, "account": ACCOUNT})
    )
    scope = page1.get("scope") or {}
    assert scope.get("global") is False, f"scope.global: {scope.get('global')!r}"
    chat = scope.get("chat") or {}
    assert isinstance(chat.get("id"), int) and not isinstance(chat.get("id"), bool), f"scope.chat.id: {chat.get('id')!r}"
    assert chat.get("type") == "user", f"scope.chat.type: {chat.get('type')!r}"
    assert isinstance(chat.get("title"), str) and chat["title"], f"scope.chat.title: {chat.get('title')!r}"
    assert chat.get("is_forum") is False, f"scope.chat.is_forum: {chat.get('is_forum')!r}"
    assert scope.get("topic") is None
    items1 = page1.get("items")
    assert isinstance(items1, list) and len(items1) == 3, f"limit=3 ile 3 öğe beklendi: {items1!r}"
    assert page1.get("count") == len(items1)
    for item in items1:
        _assert_search_item(item)
        assert item["chat"]["id"] == chat["id"], f"me aramasında chat.id: {item['chat']['id']!r} != {chat['id']!r}"
    ids1 = [int(it["message"]["id"]) for it in items1]
    assert ids1 == sorted(ids1, reverse=True), f"me araması yeni→eski sıralı değil: {ids1}"
    assert any("tgapi" in (it["message"].get("text") or "").lower() for it in items1)
    # offset_id: son öğenin ID'sinden daha eski sonuçlar
    page2 = assert_ok(
        api.get(
            "/v1/search",
            params={"q": "TGAPI", "chat": "me", "limit": 3, "offset_id": ids1[-1], "account": ACCOUNT},
        )
    )
    items2 = page2.get("items")
    assert isinstance(items2, list) and items2, f"offset_id={ids1[-1]} sonrası sayfa boş: {page2!r}"
    ids2 = [int(it["message"]["id"]) for it in items2]
    assert all(mid < ids1[-1] for mid in ids2), f"offset_id={ids1[-1]} sonrası daha eski ID'ler beklenir: {ids2}"
    assert not (set(ids1) & set(ids2)), f"sayfalar çakışıyor: {ids1} vs {ids2}"
    assert ids2 == sorted(ids2, reverse=True), f"offset sayfası yeni→eski sıralı değil: {ids2}"
    assert page2.get("count") == len(items2)


def test_search_limit_1(api, phase1):
    """`limit=1` → en fazla 1 öğe; count == len(items)."""
    data = assert_ok(api.get("/v1/search", params={"q": "Regular Show", "limit": 1, "account": ACCOUNT}))
    items = data.get("items")
    assert isinstance(items, list) and len(items) == 1, f"limit=1 ile 1 öğe beklendi: {items!r}"
    assert data.get("count") == 1
    _assert_search_item(items[0])


@pytest.mark.parametrize(
    "params,note",
    [
        ({"q": ""}, "q boş"),
        ({}, "q yok"),
        ({"q": "a" * 201}, "q > 200"),
        ({"q": "x", "topic": 5}, "topic chat'siz"),
        ({"q": "x", "chat": RS_CHAT, "topic": 0}, "topic 0"),
        ({"q": "x", "limit": 0}, "limit 0"),
        ({"q": "x", "limit": 101}, "limit 101"),
    ],
)
def test_search_validation_422(api, phase1, params, note):
    """Geçersiz arama parametreleri → 422 `VALIDATION_ERROR`."""
    resp = api.get("/v1/search", params={"account": ACCOUNT, **params})
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_search_non_forum_with_topic_400(api, phase1):
    """Forum olmayan sohbet + `topic` → 400 `NOT_A_FORUM` (retryable=false)."""
    resp = api.get(
        "/v1/search",
        params={"q": "x", "chat": NON_FORUM_CHAT, "topic": 5, "account": ACCOUNT},
    )
    assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)


def test_search_auth_401_and_bearer_ok(http, bearer, phase1):
    """Arama auth ister: anahtarsız 401 `UNAUTHORIZED`; Bearer ile 200."""
    anon = http.get("/v1/search", params={"q": "Regular Show", "limit": 1})
    assert_error(anon, status=401, code="UNAUTHORIZED", retryable=False)
    data = assert_ok(bearer.get("/v1/search", params={"q": "Regular Show", "limit": 1}))
    assert isinstance(data.get("items"), list) and data.get("count") == len(data["items"]), f"bearer arama: {data!r}"
    assert (data.get("scope") or {}).get("global") is True


# ===========================================================================
# §14 — Precheck: salt okunur grup taraması
# ===========================================================================
def test_precheck_group_caption_match_msg256(api, precheck_live, phase1, make_file):
    """RS topic 180: msg 256 caption'ı + küçük yerel dosya → exists=true, telegram msg 256, reasons=['caption']."""
    msg256 = _messages(api, limit=1, chat=RS_CHAT, topic=RS_TOPIC)[0]
    assert int(msg256["id"]) == 256
    caption = msg256.get("text") or ""
    assert "Eileen" in caption, f"msg 256 caption beklenmedik: {caption!r}"
    local = make_file("feat_kucuk_dosya.bin", 300)
    sha = _sha256_file(local)
    resp = api.post(
        "/v1/uploads/precheck",
        json={
            "account": ACCOUNT,
            "target": RS_CHAT,
            "topic": RS_TOPIC,
            "caption": caption,
            "file_path": str(local),
            "scan_limit": 100,
        },
    )
    data = assert_ok(resp)
    assert data.get("exists") is True, f"msg 256 caption eşleşmesi bulunamadı: {data!r}"
    matches = data.get("matches")
    assert isinstance(matches, list) and matches, f"matches: {matches!r}"
    hits = [m for m in matches if m.get("source") == "telegram" and m.get("message_id") == 256]
    assert len(hits) == 1, f"telegram msg 256 eşleşmesi yok/çok: {matches!r}"
    m = hits[0]
    assert m.get("job_id") is None, f"telegram eşleşmesinde job_id null olmalı: {m.get('job_id')!r}"
    assert m.get("reasons") == ["caption"], f"dosya adı/boyutu farklı; reasons yalnız ['caption'] olmalı: {m.get('reasons')!r}"
    assert m.get("caption") == caption, f"eşleşme caption: {m.get('caption')!r}"
    if m.get("date") is not None:
        _assert_iso(m["date"], "precheck.match.date")
    doc = m.get("document")
    assert isinstance(doc, dict), f"precheck match document: {doc!r}"
    assert doc.get("id") not in (None, 0, ""), f"match document.id: {doc.get('id')!r}"
    assert doc.get("name") == "temp_S07E14.mp4", f"match document.name: {doc.get('name')!r}"
    assert doc.get("size") == 130249653, f"match document.size: {doc.get('size')!r}"
    assert doc.get("mime") == "video/mp4", f"match document.mime: {doc.get('mime')!r}"
    assert doc.get("has_video_attribute") is True, f"match document.has_video_attribute: {doc.get('has_video_attribute')!r}"
    _assert_media_fields(doc, expect_positive=True, label="precheck match msg 256")
    assert (doc["width"], doc["height"]) == (1600, 900), f"match document çözünürlük: {doc['width']}x{doc['height']}"

    scanned = data.get("scanned")
    assert isinstance(scanned, dict), f"scanned: {scanned!r}"
    tm = scanned.get("telegram_messages")
    lu = scanned.get("local_uploads")
    assert isinstance(tm, int) and not isinstance(tm, bool) and 1 <= tm <= 100, f"scanned.telegram_messages: {tm!r}"
    assert isinstance(lu, int) and not isinstance(lu, bool) and lu >= 0, f"scanned.local_uploads: {lu!r}"
    target = data.get("target")
    assert isinstance(target, dict), f"target: {target!r}"
    assert target.get("id") == int(RS_CHAT), f"target.id: {target.get('id')!r}"
    assert target.get("is_forum") is True, f"target.is_forum: {target.get('is_forum')!r}"
    assert isinstance(target.get("title"), str) and target["title"]
    assert data.get("topic") == RS_TOPIC, f"topic: {data.get('topic')!r}"
    file_info = data.get("file")
    assert isinstance(file_info, dict), f"file: {file_info!r}"
    assert Path(file_info["path"]).resolve() == local.resolve(), f"file.path: {file_info.get('path')!r}"
    assert file_info.get("name") == local.name, f"file.name: {file_info.get('name')!r}"
    assert file_info.get("size") == 300, f"file.size: {file_info.get('size')!r}"
    assert file_info.get("sha256") == sha and HEX64.match(file_info["sha256"]), f"file.sha256: {file_info.get('sha256')!r}"
    query = data.get("query")
    assert isinstance(query, dict), f"query: {query!r}"
    assert query.get("caption") == caption, f"query.caption: {query.get('caption')!r}"
    assert query.get("hash") == sha, f"file_path varken query.hash dosya hash'i olmalı: {query.get('hash')!r}"


def test_precheck_group_wrong_caption_other_file_false(api, precheck_live, other_file, run_token):
    """RS topic 180: yanlış caption + farklı dosya (ad/boyut/hash eşleşmez) → exists=false, matches=[]."""
    wrong_caption = f"TGAPI FEAT {run_token} yanlis caption — eslesmemeli"
    sha = _sha256_file(other_file)
    resp = api.post(
        "/v1/uploads/precheck",
        json={
            "account": ACCOUNT,
            "target": RS_CHAT,
            "topic": RS_TOPIC,
            "caption": wrong_caption,
            "file_path": str(other_file),
            "scan_limit": 100,
        },
    )
    data = assert_ok(resp)
    assert data.get("exists") is False, f"yanlış caption + farklı dosya eşleşmemeli: {data!r}"
    assert data.get("matches") == [], f"matches boş olmalı: {data.get('matches')!r}"
    scanned = data.get("scanned") or {}
    assert isinstance(scanned.get("telegram_messages"), int) and scanned["telegram_messages"] >= 1
    assert isinstance(scanned.get("local_uploads"), int)
    target = data.get("target") or {}
    assert target.get("id") == int(RS_CHAT) and target.get("is_forum") is True
    assert data.get("topic") == RS_TOPIC
    file_info = data.get("file") or {}
    assert file_info.get("name") == other_file.name and file_info.get("size") == 1234
    assert file_info.get("sha256") == sha
    query = data.get("query") or {}
    assert query.get("caption") == wrong_caption
    assert query.get("hash") == sha, f"query.hash: {query.get('hash')!r}"


@pytest.mark.parametrize(
    "body,status,codes,note",
    [
        ({"caption": "x"}, 422, ("VALIDATION_ERROR",), "target yok"),
        ({"target": "me", "scan_limit": 0}, 422, ("VALIDATION_ERROR",), "scan_limit 0"),
        ({"target": "me", "scan_limit": 201}, 422, ("VALIDATION_ERROR",), "scan_limit 201"),
        ({"target": "me", "hash": "xyz"}, 422, ("VALIDATION_ERROR",), "hash formatı"),
        ({"target": "me", "hash": "a" * 63}, 422, ("VALIDATION_ERROR",), "hash 63 hex"),
        ({"target": "me", "hash": "g" * 64}, 422, ("VALIDATION_ERROR",), "hash non-hex"),
        ({"target": "me", "file_path": "/tmp/tgapi_feat_olmayan_dosya_zzz.bin"}, 400, ("FILE_NOT_FOUND",), "file yok"),
        ({"target": "me", "file_path": "/etc/passwd"}, (400, 403), ("PATH_NOT_ALLOWED",), "izin dışı dosya"),
    ],
)
def test_precheck_validation_errors(api, precheck_live, body, status, codes, note):
    """Precheck doğrulama/ dosya hataları: 422 / `FILE_NOT_FOUND` / `PATH_NOT_ALLOWED` (retryable=false)."""
    resp = api.post("/v1/uploads/precheck", json={"account": ACCOUNT, **body})
    assert_error(resp, status=status, codes=codes, retryable=False)


def test_precheck_non_forum_with_topic_400(api, precheck_live):
    """`me` + `topic` → 400 `NOT_A_FORUM` (taranmaz; dosya gerekmez)."""
    resp = api.post(
        "/v1/uploads/precheck",
        json={"account": ACCOUNT, "target": "me", "topic": 2, "caption": "x"},
    )
    assert_error(resp, status=400, code="NOT_A_FORUM", retryable=False)


# ===========================================================================
# §14 — Precheck: `me` hash defteri + `precheck:true` akışı
# ===========================================================================
def test_precheck_me_same_file_same_caption_hash_and_telegram(api, precheck_live, uploaded_video):
    """`me`: aynı dosya + aynı caption → exists=true; telegram (caption/size/name) + uploads (hash) eşleşmeleri."""
    video = uploaded_video
    mp4, caption, sha = video["path"], video["caption"], video["sha256"]
    result = video["final"]["result"]
    msg_id, job_id = int(result["message_id"]), str(video["job"]["id"])
    data = assert_ok(
        api.post(
            "/v1/uploads/precheck",
            json={
                "account": ACCOUNT,
                "target": TARGET,
                "caption": caption,
                "file_path": str(mp4),
                "scan_limit": 100,
            },
        )
    )
    assert data.get("exists") is True, f"me aynı dosya+caption eşleşmesi: {data!r}"
    matches = data.get("matches")
    assert isinstance(matches, list) and matches, f"matches: {matches!r}"
    telegram = [m for m in matches if m.get("source") == "telegram"]
    uploads = [m for m in matches if m.get("source") == "uploads"]
    assert telegram, f"telegram eşleşmesi yok: {matches!r}"
    assert uploads, f"uploads (hash defteri) eşleşmesi yok: {matches!r}"
    tm = [m for m in telegram if m.get("message_id") == msg_id]
    assert len(tm) == 1, f"telegram eşleşmesi msg {msg_id} bulunamadı: {telegram!r}"
    tm = tm[0]
    assert tm.get("job_id") is None, f"telegram match job_id null olmalı: {tm.get('job_id')!r}"
    assert tm.get("caption") == caption, f"telegram match caption: {tm.get('caption')!r}"
    reasons = tm.get("reasons") or []
    assert "caption" in reasons, f"telegram reasons caption içermeli: {reasons!r}"
    assert "size" in reasons and "name" in reasons, f"aynı ad+boyut için reasons size/name içermeli: {reasons!r}"
    # telegram eşleşmeleri yeni önce (message_id azalan)
    tids = [int(m["message_id"]) for m in telegram if isinstance(m.get("message_id"), int)]
    assert tids == sorted(tids, reverse=True), f"telegram eşleşmeleri yeni önce değil: {tids}"
    um = uploads[0]
    assert um.get("reasons") == ["hash"], f"uploads eşleşmesi reasons ['hash'] olmalı: {um.get('reasons')!r}"
    assert um.get("message_id") == msg_id, f"uploads match message_id: {um.get('message_id')!r} != {msg_id}"
    assert um.get("job_id") == job_id, f"uploads match job_id: {um.get('job_id')!r} != {job_id}"
    assert um.get("caption") == caption, f"uploads match caption: {um.get('caption')!r}"

    scanned = data.get("scanned") or {}
    assert isinstance(scanned.get("telegram_messages"), int) and 1 <= scanned["telegram_messages"] <= 100
    assert isinstance(scanned.get("local_uploads"), int) and scanned["local_uploads"] >= 1, f"local_uploads: {scanned!r}"
    target = data.get("target") or {}
    assert isinstance(target.get("id"), int) and target.get("type") == "user" and target.get("is_forum") is False, f"target: {target!r}"
    assert data.get("topic") is None
    file_info = data.get("file") or {}
    assert Path(file_info["path"]).resolve() == mp4.resolve()
    assert file_info.get("name") == mp4.name and file_info.get("size") == video["size"]
    assert file_info.get("sha256") == sha and HEX64.match(file_info["sha256"])
    query = data.get("query") or {}
    assert query.get("caption") == caption
    assert query.get("hash") == sha, f"file_path varken query.hash dosya hash'i olmalı: {query.get('hash')!r}"


def test_precheck_me_hash_only(api, precheck_live, uploaded_video):
    """`me`: yalnız `hash` (file_path/caption yok) → uploads kaydından exists=true; `file` null."""
    video = uploaded_video
    sha = video["sha256"]
    result = video["final"]["result"]
    msg_id = int(result["message_id"])
    data = assert_ok(
        api.post(
            "/v1/uploads/precheck",
            json={"account": ACCOUNT, "target": TARGET, "hash": sha, "scan_limit": 100},
        )
    )
    assert data.get("exists") is True, f"hash-only eşleşmesi: {data!r}"
    assert data.get("file") is None, f"file_path verilmedi; file null olmalı: {data.get('file')!r}"
    matches = data.get("matches")
    assert isinstance(matches, list) and matches, f"matches: {matches!r}"
    assert all(m.get("source") == "uploads" for m in matches), f"hash-only'de yalnız uploads eşleşmesi beklenir: {matches!r}"
    um = matches[0]
    assert um.get("reasons") == ["hash"], f"uploads reasons: {um.get('reasons')!r}"
    assert um.get("message_id") == msg_id, f"uploads match message_id: {um.get('message_id')!r} != {msg_id}"
    assert um.get("job_id") == video["job"]["id"]
    query = data.get("query") or {}
    assert query.get("hash") == sha, f"query.hash: {query.get('hash')!r}"
    assert not query.get("caption"), f"caption verilmedi; query.caption boş olmalı: {query.get('caption')!r}"
    scanned = data.get("scanned") or {}
    assert isinstance(scanned.get("local_uploads"), int) and scanned["local_uploads"] >= 1


def test_precheck_me_same_file_different_caption_hash_reason(api, precheck_live, uploaded_video):
    """`me`: aynı dosya farklı caption → exists=true; uploads ['hash'] + telegram ['size','name'] (caption yok)."""
    video = uploaded_video
    mp4, sha = video["path"], video["sha256"]
    msg_id = int(video["final"]["result"]["message_id"])
    wrong_caption = f"TGAPI FEAT {video['caption']} FARKLI"
    data = assert_ok(
        api.post(
            "/v1/uploads/precheck",
            json={
                "account": ACCOUNT,
                "target": TARGET,
                "caption": wrong_caption,
                "file_path": str(mp4),
                "scan_limit": 100,
            },
        )
    )
    assert data.get("exists") is True, f"aynı dosya farklı caption hash nedeniyle eşleşmeli: {data!r}"
    matches = data.get("matches") or []
    uploads = [m for m in matches if m.get("source") == "uploads"]
    assert uploads and "hash" in (uploads[0].get("reasons") or []), f"uploads hash eşleşmesi yok: {matches!r}"
    assert uploads[0].get("message_id") == msg_id
    telegram = [m for m in matches if m.get("source") == "telegram" and m.get("message_id") == msg_id]
    assert telegram, f"aynı ad+boyut telegram eşleşmesi yok: {matches!r}"
    reasons = set(telegram[0].get("reasons") or [])
    assert "caption" not in reasons, f"farklı caption'da 'caption' nedeni olmamalı: {reasons!r}"
    assert {"size", "name"} <= reasons, f"aynı ad+boyut için size/name nedenleri beklenir: {reasons!r}"
    query = data.get("query") or {}
    assert query.get("caption") == wrong_caption
    assert query.get("hash") == sha


def test_precheck_me_different_file_false(api, precheck_live, uploaded_video, other_file, run_token):
    """`me`: hiç yüklenmemiş farklı dosya + yanlış caption → exists=false, matches=[]."""
    wrong_caption = f"TGAPI FEAT {run_token} farkli dosya — eslesmemeli"
    sha = _sha256_file(other_file)
    data = assert_ok(
        api.post(
            "/v1/uploads/precheck",
            json={
                "account": ACCOUNT,
                "target": TARGET,
                "caption": wrong_caption,
                "file_path": str(other_file),
                "scan_limit": 100,
            },
        )
    )
    assert data.get("exists") is False, f"farklı dosya eşleşmemeli: {data!r}"
    assert data.get("matches") == [], f"matches boş olmalı: {data.get('matches')!r}"
    scanned = data.get("scanned") or {}
    assert isinstance(scanned.get("telegram_messages"), int) and scanned["telegram_messages"] >= 1
    assert isinstance(scanned.get("local_uploads"), int) and scanned["local_uploads"] >= 1
    file_info = data.get("file") or {}
    assert Path(file_info["path"]).resolve() == other_file.resolve()
    assert file_info.get("name") == other_file.name and file_info.get("size") == 1234
    assert file_info.get("sha256") == sha
    query = data.get("query") or {}
    assert query.get("caption") == wrong_caption
    assert query.get("hash") == sha


def test_upload_precheck_duplicate_409_no_message(api, uploaded_video):
    """`precheck:true` + aynı dosya/caption → 409 `DUPLICATE_UPLOAD`; `details.matches` dolu; job/mesaj oluşmaz."""
    video = uploaded_video
    mp4, caption = video["path"], video["caption"]
    msg_id = int(video["final"]["result"]["message_id"])
    job_id = str(video["job"]["id"])
    body = {"account": ACCOUNT, "file_path": str(mp4), "target": TARGET, "caption": caption, "precheck": True}
    resp = api.post("/v1/uploads", json=body)
    err_body = assert_error(resp, status=409, code="DUPLICATE_UPLOAD", retryable=False)
    err = err_body.get("error") or {}
    details = err.get("details")
    assert isinstance(details, dict), f"409 details dict değil: {err!r}"
    matches = details.get("matches")
    assert isinstance(matches, list) and matches, f"details.matches boş: {details!r}"
    assert any(m.get("source") == "telegram" and m.get("message_id") == msg_id for m in matches), (
        f"details.matches'ta telegram msg {msg_id} yok: {matches!r}"
    )
    assert any(m.get("source") == "uploads" and "hash" in (m.get("reasons") or []) for m in matches), (
        f"details.matches'ta hash eşleşmesi yok: {matches!r}"
    )
    scanned = details.get("scanned")
    assert isinstance(scanned, dict), f"details.scanned: {scanned!r}"
    assert isinstance(scanned.get("telegram_messages"), int) and scanned["telegram_messages"] >= 1
    assert isinstance(scanned.get("local_uploads"), int) and scanned["local_uploads"] >= 1

    # Yeni mesaj oluşmadı: aynı caption'a sahip tek mesaj (ilk upload) kalmalı.
    time.sleep(0.4)
    same_msgs = [m for m in _messages(api, limit=100) if (m.get("text") or "") == caption]
    assert [int(m["id"]) for m in same_msgs] == [msg_id], (
        f"409'a rağmen yeni mesaj oluştu: {[(m['id'], m.get('text')) for m in same_msgs]!r}"
    )
    # Job oluşmadı: aynı dosya+caption için tek upload job'ı (ilk upload) kalmalı.
    jobs = assert_ok(api.get("/v1/jobs", params={"kind": "upload", "account": ACCOUNT, "limit": 100}))
    same_jobs = [
        j
        for j in jobs["items"]
        if (j.get("request") or {}).get("file_path") == str(mp4)
        and (j.get("request") or {}).get("caption") == caption
        and (j.get("request") or {}).get("target") == TARGET
    ]
    assert [j["id"] for j in same_jobs] == [job_id], (
        f"409'a rağmen job oluştu: {[(j['id'], j.get('status')) for j in same_jobs]!r}"
    )


def test_upload_precheck_ignored_for_dry_run(api, uploaded_video):
    """`precheck:true` + `dry_run:true` + aynı dosya/caption → precheck yok sayılır: 202 job, done, mesaj yok."""
    video = uploaded_video
    mp4, caption = video["path"], video["caption"]
    msg_id = int(video["final"]["result"]["message_id"])
    body = {
        "account": ACCOUNT,
        "file_path": str(mp4),
        "target": TARGET,
        "caption": caption,
        "precheck": True,
        "dry_run": True,
        "concurrency": 8,
    }
    resp = api.post("/v1/uploads", json=body)
    job = assert_ok(resp, statuses=(202,))
    assert job.get("kind") == "upload", f"dry-run precheck job.kind: {job.get('kind')!r}"
    assert (job.get("request") or {}).get("dry_run") is True, f"job.request.dry_run: {job.get('request', {}).get('dry_run')!r}"
    assert (job.get("request") or {}).get("precheck") is True, f"job.request.precheck: {job.get('request', {}).get('precheck')!r}"
    final = wait_job(api, job["id"], timeout=120)
    assert final.get("status") == "done", f"dry-run precheck job: {final.get('status')} error={final.get('error')!r}"
    result = final.get("result") or {}
    assert result.get("dry_run") is True, f"dry-run sonucu dry_run=true değil: {result!r}"
    time.sleep(0.4)
    same_msgs = [m for m in _messages(api, limit=100) if (m.get("text") or "") == caption]
    assert [int(m["id"]) for m in same_msgs] == [msg_id], (
        f"dry-run precheck'e rağmen yeni mesaj oluştu: {[(m['id'], m.get('text')) for m in same_msgs]!r}"
    )


# ===========================================================================
# §15 — İndirme
# ===========================================================================
def test_downloads_require_auth_401(http, downloads_live, bin_message):
    """İndirme ucu anahtarsız 401 `UNAUTHORIZED` (JSON zarf); job/dizin oluşmaz."""
    resp = http.post(
        "/v1/downloads",
        json={"account": ACCOUNT, "chat": "me", "message_id": int(bin_message["id"]), "dest_dir": "/tmp/tgai_dl_unauth"},
    )
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)
    assert not Path("/tmp/tgai_dl_unauth").exists(), "401'e rağmen dest_dir oluşmuş"


def test_download_validation_and_errors(api, downloads_live, dl_dir, bin_message, other_file):
    """Kaynak/limit/link/dest/filename doğrulamaları: 422, 400 `LINK_INVALID`, 403 `PATH_NOT_ALLOWED`, 400 `DEST_INVALID`."""
    mid = int(bin_message["id"])
    dest = str(dl_dir)
    cases: list[tuple[dict[str, Any], Any, tuple[str, ...], str]] = [
        ({"account": ACCOUNT, "dest_dir": dest}, 422, ("VALIDATION_ERROR",), "kaynak yok"),
        ({"account": ACCOUNT, "chat": "me", "dest_dir": dest}, 422, ("VALIDATION_ERROR",), "chat var message_id yok"),
        ({"account": ACCOUNT, "message_id": mid, "dest_dir": dest}, 422, ("VALIDATION_ERROR",), "message_id var chat yok"),
        (
            {
                "account": ACCOUNT,
                "message_link": "https://t.me/c/3930719892/256",
                "chat": "me",
                "message_id": mid,
                "dest_dir": dest,
            },
            422,
            ("VALIDATION_ERROR",),
            "message_link + chat/message_id birlikte",
        ),
        ({"account": ACCOUNT, "message_link": "https://example.com/x", "dest_dir": dest}, 400, ("LINK_INVALID",), "link biçimi"),
        ({"account": ACCOUNT, "message_link": "not-a-link", "dest_dir": dest}, 400, ("LINK_INVALID",), "link biçimi 2"),
        (
            {"account": ACCOUNT, "chat": "me", "message_id": mid, "dest_dir": "/etc/tgai_qa_dl_zzz"},
            (400, 403),
            ("PATH_NOT_ALLOWED",),
            "dest izin dışı",
        ),
        (
            {"account": ACCOUNT, "chat": "me", "message_id": mid, "dest_dir": str(other_file)},
            400,
            ("DEST_INVALID", "VALIDATION_ERROR"),
            "dest bir dosya",
        ),
        (
            {"account": ACCOUNT, "chat": "me", "message_id": mid, "dest_dir": dest, "filename": "../x.bin"},
            422,
            ("VALIDATION_ERROR",),
            "filename ..",
        ),
        (
            {"account": ACCOUNT, "chat": "me", "message_id": mid, "dest_dir": dest, "filename": "a/b.bin"},
            422,
            ("VALIDATION_ERROR",),
            "filename /",
        ),
    ]
    for body, status, codes, note in cases:
        resp = api.post("/v1/downloads", json=body)
        assert_error(resp, status=status, codes=codes, retryable=False)
    assert not Path("/etc/tgai_qa_dl_zzz").exists(), "izin dışı dest_dir oluşturulmuş"
    # Geçersiz istekler için dosya/part oluşmamış olmalı (dl_dir testin başında yoktu; dest file'a işaret ediyordu).
    if dl_dir.exists():
        leftovers = [p for p in dl_dir.rglob("*") if p.is_file()]
        assert not leftovers, f"geçersiz indirme istekleri dosya bıraktı: {leftovers!r}"


def test_download_me_small_file_size_sha256(api, dl_first, dl_dir, bin_message):
    """`me` mevcut 2048 B `.bin` indirme: 202 → done; dosya boyutu, sha256, `verification.size_ok`, kaynak/chat profili."""
    result = dl_first.get("result")
    assert isinstance(result, dict), f"download result dict değil: {result!r}"
    for key in (
        "source",
        "path",
        "file_name",
        "size",
        "bytes",
        "sha256",
        "media_type",
        "duration",
        "width",
        "height",
        "dest_dir",
        "verification",
    ):
        assert key in result, f"download result'ta {key} yok: {sorted(result)}"
    path = Path(result["path"])
    assert path.is_file(), f"indirilen dosya yok: {result['path']!r}"
    assert path.parent.resolve() == dl_dir.resolve(), f"dosya {path} hedef dizin {dl_dir} altında değil"
    expected = dl_first["expected_size"]
    assert expected == 2048, f"me .bin mesajı boyutu 2048 bekleniyordu: {expected}"
    assert result["size"] == expected, f"result.size {result['size']!r} != {expected}"
    assert result["bytes"] == result["size"], f"result.bytes {result['bytes']!r} != size {result['size']!r}"
    assert path.stat().st_size == result["size"] == expected, f"disk boyutu {path.stat().st_size} != result.size {result['size']}"
    assert isinstance(result["sha256"], str) and HEX64.match(result["sha256"]), f"sha256 64 hex değil: {result['sha256']!r}"
    actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["sha256"] == actual_sha, f"result.sha256 {result['sha256']!r} != dosya sha256 {actual_sha!r}"
    ver = result["verification"]
    assert isinstance(ver, dict), f"verification: {ver!r}"
    assert ver.get("size_ok") is True, f"verification.size_ok: {ver.get('size_ok')!r}"
    assert ver.get("expected_size") == expected, f"verification.expected_size: {ver.get('expected_size')!r} != {expected}"
    assert ver.get("sha256") == result["sha256"], f"verification.sha256: {ver.get('sha256')!r} != result.sha256"
    assert result["media_type"] == "document", f"media_type: {result['media_type']!r}"
    assert result["duration"] is None and result["width"] is None and result["height"] is None, (
        f"belge medya meta null olmalı: {result['duration']!r}/{result['width']!r}/{result['height']!r}"
    )
    src = result["source"]
    assert isinstance(src, dict), f"source: {src!r}"
    for key in ("chat", "message_id", "message_link", "topic"):
        assert key in src, f"source.{key} yok: {sorted(src)}"
    assert src["message_id"] == dl_first["message_id"], f"source.message_id: {src['message_id']!r} != {dl_first['message_id']}"
    assert src["message_link"] is None, f"chat+message_id kaynağında message_link null olmalı: {src['message_link']!r}"
    assert src["topic"] is None, f"source.topic: {src['topic']!r}"
    chat = src["chat"]
    assert isinstance(chat, dict), f"source.chat: {chat!r}"
    assert isinstance(chat.get("id"), int) and not isinstance(chat.get("id"), bool), f"source.chat.id: {chat.get('id')!r}"
    assert chat.get("type") == "user", f"source.chat.type: {chat.get('type')!r}"
    assert isinstance(chat.get("title"), str) and chat["title"], f"source.chat.title: {chat.get('title')!r}"
    assert "is_forum" in chat and chat["is_forum"] is False, f"source.chat.is_forum: {chat.get('is_forum')!r}"
    assert "username" in chat and (chat["username"] is None or isinstance(chat["username"], str))
    assert result["file_name"] == dl_first["doc_name"] == path.name, (
        f"file_name {result['file_name']!r} belge adı {dl_first['doc_name']!r} / disk adı {path.name!r} ile uyuşmuyor"
    )
    assert Path(result["dest_dir"]).resolve() == dl_dir.resolve(), f"result.dest_dir: {result['dest_dir']!r}"
    # GET /v1/jobs/{id}: aynı sonuç
    live = assert_ok(api.get(f"/v1/jobs/{dl_first['job']['id']}"))
    assert live.get("status") == "done", f"GET job status: {live.get('status')!r}"
    lr = live.get("result") or {}
    assert lr.get("path") == result["path"] and lr.get("sha256") == result["sha256"] and lr.get("size") == result["size"]
    assert (lr.get("verification") or {}).get("size_ok") is True
    # kaynak mesajın belge boyutu
    msg = _msg_by_id(_messages(api, limit=100), dl_first["message_id"])
    assert msg is not None, f"kaynak mesaj {dl_first['message_id']} me listesinde yok"
    assert (msg.get("media") or {}).get("document", {}).get("size") == expected


def test_download_second_gets_suffix_first_preserved(api, dl_first, dl_dir, bin_message):
    """Aynı hedefe ikinci indirme → otomatik sonek `ad (1).ext`; ilk dosya korunur, içerik aynı."""
    first = dl_first["result"]
    first_path = Path(first["path"])
    first_bytes = first_path.read_bytes()
    first_sha = first["sha256"]
    body = {"account": ACCOUNT, "chat": "me", "message_id": dl_first["message_id"], "dest_dir": str(dl_dir)}
    job = assert_ok(api.post("/v1/downloads", json=body), statuses=(202,))
    assert job.get("kind") == "download"
    final = wait_job(api, job["id"], timeout=120)
    assert final.get("status") == "done", f"ikinci indirme done olmadı: {final.get('status')} error={final.get('error')!r}"
    second = final.get("result")
    assert isinstance(second, dict), f"ikinci result: {second!r}"
    second_path = Path(second["path"])
    assert second_path.is_file(), f"ikinci dosya yok: {second['path']!r}"
    assert second_path != first_path, f"ikinci indirme aynı yola yazdı (mevcut dosya ezilmemeli): {first_path}"
    stem, suffix = first_path.stem, first_path.suffix
    assert second_path.name == f"{stem} (1){suffix}", (
        f"otomatik sonek 'ad (1).ext' beklendi; gelen: {second_path.name!r} (ilk: {first_path.name!r})"
    )
    assert second["file_name"] == second_path.name, f"result.file_name: {second['file_name']!r}"
    assert first_path.is_file() and first_path.read_bytes() == first_bytes, "ilk dosya korunmadı/değişti"
    assert first_path.stat().st_size == first["size"] == 2048
    assert second["sha256"] == first_sha == hashlib.sha256(second_path.read_bytes()).hexdigest(), (
        "ikinci dosya sha256 ilk dosyayla aynı olmalı"
    )
    assert second["size"] == first["size"] and second["bytes"] == first["size"]
    assert (second.get("verification") or {}).get("size_ok") is True
    assert second["path"] != first["path"]
    assert second["dest_dir"] == first["dest_dir"], "dest_dir aynı kalmalı"
    files = sorted(p.name for p in dl_dir.iterdir() if p.is_file())
    assert files == sorted([first_path.name, second_path.name]), f"hedef dizindeki dosyalar: {files!r}"


def test_download_no_media_and_message_not_found(api, downloads_live, dl_dir, phase1):
    """Metin mesajı → job `failed` `NO_MEDIA`; olmayan mesaj → job `failed` `MESSAGE_NOT_FOUND`; dosya/part yok."""
    text_msg = _find_text_message(api)
    nomedia_dir = dl_dir / "nomedya"
    job = assert_ok(
        api.post(
            "/v1/downloads",
            json={"account": ACCOUNT, "chat": "me", "message_id": int(text_msg["id"]), "dest_dir": str(nomedia_dir)},
        ),
        statuses=(202,),
    )
    assert job.get("kind") == "download", f"NO_MEDIA job.kind: {job.get('kind')!r}"
    final = wait_job(api, job["id"], timeout=90)
    assert final.get("status") == "failed", (
        f"metin mesajı indirmesi failed olmalı: {final.get('status')} result={final.get('result')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict), f"NO_MEDIA error: {err!r}"
    assert err.get("code") == "NO_MEDIA", f"error.code: {err.get('code')!r} (mesaj id={text_msg['id']})"
    assert err.get("retryable") is False, f"NO_MEDIA retryable=false olmalı: {err!r}"
    assert final.get("result") is None, f"failed NO_MEDIA job'da result null olmalı: {final.get('result')!r}"
    assert not [p for p in nomedia_dir.rglob("*") if p.is_file()] if nomedia_dir.exists() else True, (
        "NO_MEDIA job'ı dosya bıraktı"
    )

    nf_dir = dl_dir / "bulunamadi"
    job2 = assert_ok(
        api.post(
            "/v1/downloads",
            json={"account": ACCOUNT, "chat": "me", "message_id": 999999999, "dest_dir": str(nf_dir)},
        ),
        statuses=(202,),
    )
    final2 = wait_job(api, job2["id"], timeout=90)
    assert final2.get("status") == "failed", f"olmayan mesaj indirmesi failed olmalı: {final2.get('status')}"
    err2 = final2.get("error")
    assert isinstance(err2, dict), f"MESSAGE_NOT_FOUND error: {err2!r}"
    assert err2.get("code") in ("MESSAGE_NOT_FOUND", "NOT_FOUND"), f"error.code: {err2.get('code')!r}"
    assert err2.get("retryable") is False, f"MESSAGE_NOT_FOUND retryable=false olmalı: {err2!r}"
    assert final2.get("result") is None, f"failed NOT_FOUND job'da result null olmalı: {final2.get('result')!r}"
    assert not [p for p in nf_dir.rglob("*") if p.is_file()] if nf_dir.exists() else True, (
        "MESSAGE_NOT_FOUND job'ı dosya bıraktı"
    )


def test_download_idempotency_replay_and_conflict(api, downloads_live, dl_dir, bin_message):
    """Aynı anahtar + aynı gövde → 200 replay + `X-Idempotent-Replay: true`; farklı gövde → 409 `IDEMPOTENCY_CONFLICT`."""
    key = f"dl-idem-{unique_id()}"
    dest = dl_dir / "idem"
    base = {
        "account": ACCOUNT,
        "chat": "me",
        "message_id": int(bin_message["id"]),
        "dest_dir": str(dest),
        "idempotency_key": key,
    }
    first_resp = api.post("/v1/downloads", json=base)
    job = assert_ok(first_resp, statuses=(202,))
    assert job.get("kind") == "download", f"idempotent download kind: {job.get('kind')!r}"
    assert job.get("idempotency_key") == key, f"job.idempotency_key: {job.get('idempotency_key')!r}"

    replay_resp = api.post("/v1/downloads", json=base)
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay.get("id") == job["id"], f"replay farklı job döndürdü: {replay.get('id')!r} != {job['id']!r}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )
    assert replay.get("kind") == "download"

    conflict_resp = api.post("/v1/downloads", json={**base, "filename": "baska_ad.bin"})
    assert_error(conflict_resp, status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)

    final = wait_job(api, job["id"], timeout=120)
    assert final.get("status") == "done", f"idempotent indirme done olmadı: {final.get('status')} error={final.get('error')!r}"
    result = final.get("result") or {}
    path = Path(result.get("path", ""))
    assert path.is_file(), f"idempotent indirme dosyası yok: {result.get('path')!r}"
    assert path.parent.resolve() == dest.resolve(), f"dosya {path} hedef {dest} altında değil"
    assert path.name == str(bin_message["media"]["document"]["name"]), f"dosya adı: {path.name!r}"
    assert result.get("size") == 2048 and (result.get("verification") or {}).get("size_ok") is True
    assert result.get("sha256") == hashlib.sha256(path.read_bytes()).hexdigest()
    files = sorted(p.name for p in dest.iterdir() if p.is_file())
    assert files == [path.name], f"idempotent replay/conflict ek dosya oluşturmuş: {files!r}"


def test_download_message_link_large_cancel_cleans_part(api, downloads_live, dl_dir, run_token):
    """`message_link` büyük video (msg 256): başlat → `downloading` sırasında cancel → `canceled`; `.part` ve hedef dosya yok."""
    dest = dl_dir / "link"
    link = "https://t.me/c/3930719892/256"
    resp = api.post("/v1/downloads", json={"account": ACCOUNT, "message_link": link, "dest_dir": str(dest)})
    job = assert_ok(resp, statuses=(202,))
    assert job.get("kind") == "download", f"link download kind: {job.get('kind')!r}"
    assert (job.get("request") or {}).get("message_link") == link, f"job.request.message_link: {job.get('request')!r}"
    job_id = job["id"]
    cancel_resp = None
    seen_downloading = False
    seen_part = False
    deadline = time.time() + 15.0
    while time.time() < deadline:
        cur = assert_ok(api.get(f"/v1/jobs/{job_id}"))
        if cur.get("status") in ("done", "failed", "canceled"):
            break
        if cur.get("status") == "downloading":
            seen_downloading = True
            # `.part` dosyası oluşmasını kısa bekle (temizliği gerçekten gözlemlemek için), sonra iptal et.
            part_deadline = time.time() + 0.8
            while time.time() < part_deadline:
                parts = [p for p in dest.iterdir() if ".part" in p.name] if dest.exists() else []
                if parts:
                    seen_part = True
                    break
                time.sleep(0.03)
            cancel_resp = api.post(f"/v1/jobs/{job_id}/cancel")
            break
        time.sleep(0.04)
    final = wait_job(api, job_id, timeout=60)
    if final.get("status") == "done":
        # Çok hızlı ortam: 130 MB iptalden önce indi; /tmp'den sil ve testi skip et (kural: büyük dosya bırakma).
        shutil.rmtree(dest, ignore_errors=True)
        pytest.skip("130 MB link indirmesi iptalden önce tamamlandı (çok hızlı ortam); dosya /tmp'den silindi")
    assert cancel_resp is not None, f"job terminal oldu ({final.get('status')}) ama cancel denenemedi"
    assert cancel_resp.status_code == 200, f"cancel HTTP {cancel_resp.status_code}: {cancel_resp.text[:300]}"
    cancel_data = (cancel_resp.json() or {}).get("data") or {}
    assert cancel_data.get("id") == job_id and cancel_data.get("kind") == "download"
    assert seen_downloading, f"job 'downloading' durumuna hiç geçmedi; son status: {final.get('status')!r}"
    assert final.get("status") == "canceled", f"link indirmesi canceled olmalı: {final.get('status')} error={final.get('error')!r}"
    err = final.get("error")
    assert isinstance(err, dict) and err.get("code") == "CANCELED", f"canceled error: {err!r}"
    assert final.get("result") is None, f"canceled job'da result null olmalı: {final.get('result')!r}"
    # `.part` temizliği + hedef dosya oluşmaması (kısa süre bekle; cleanup terminal durumla eşzamanlı olabilir).
    cleanup_deadline = time.time() + 5.0
    while time.time() < cleanup_deadline:
        leftovers = [p for p in dest.rglob("*") if p.is_file()] if dest.exists() else []
        if not leftovers:
            break
        time.sleep(0.05)
    leftovers = [p for p in dest.rglob("*") if p.is_file()] if dest.exists() else []
    assert not leftovers, (
        f"iptal sonrası dest_dir'de dosya kaldı (.part temizlenmeli, hedef oluşmamalı): "
        f"{[(p.name, p.stat().st_size) for p in leftovers]!r}"
    )
    assert not any(".part" in p.name for p in dest.rglob("*")) if dest.exists() else True
    assert not (dest / "temp_S07E14.mp4").exists(), "hedef dosya iptale rağmen oluşmuş"
    assert seen_part, "downloading sırasında .part dosyası hiç gözlenmedi (iptal çok erken olmuş olabilir)"


def test_download_jobs_kind_filter(api, downloads_live, dl_first):
    """`GET /v1/jobs?kind=download` yalnız download job'larını döner; ilk indirme job'ı listede (done)."""
    job_id = str(dl_first["job"]["id"])
    all_dl = assert_ok(api.get("/v1/jobs", params={"kind": "download", "account": ACCOUNT, "limit": 100}))
    items = all_dl.get("items")
    assert isinstance(items, list) and items, f"kind=download listesi boş: {all_dl!r}"
    assert isinstance(all_dl.get("count"), int) and all_dl["count"] >= len(items)
    assert all(j.get("kind") == "download" for j in items), f"kind=download filtresi karışık: {sorted({j.get('kind') for j in items})}"
    assert job_id in [j["id"] for j in items], f"ilk indirme job'ı ({job_id}) kind=download listesinde yok"
    done_dl = assert_ok(api.get("/v1/jobs", params={"kind": "download", "status": "done", "account": ACCOUNT, "limit": 100}))
    done_items = done_dl.get("items")
    assert isinstance(done_items, list) and done_items, f"kind=download&status=done listesi boş: {done_dl!r}"
    assert all(j.get("kind") == "download" and j.get("status") == "done" for j in done_items), (
        f"kind=download&status=done filtresi karışık: {[(j.get('kind'), j.get('status')) for j in done_items[:10]]!r}"
    )
    assert job_id in [j["id"] for j in done_items], f"ilk indirme job'ı ({job_id}) done listesinde yok"
    mine = [j for j in done_items if j["id"] == job_id][0]
    assert (mine.get("result") or {}).get("path") == dl_first["result"]["path"]
