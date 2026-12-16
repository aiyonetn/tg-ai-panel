"""Canlı API: albüm / çoklu dosya (`POST /v1/albums`) testleri — CONTRACT §19 + §19.1.

Kapsam:
- Auth: anahtarsız `POST /v1/albums` → 401 `UNAUTHORIZED`.
- Doğrulama 422 `VALIDATION_ERROR`: `items` yok; `items: []`; 11 öğe (>10);
  öğede `file_path` eksik/boş; `topic=0`; bilinmeyen ek alan (`extra="forbid"`);
  `dry_run` ek alanı (`extra="forbid"`); `part_size_kb` geçersiz (300);
  `concurrency=0`; `target` yok.
- Dosya hataları (job oluşmadan): `/etc/passwd` → 403 `PATH_NOT_ALLOWED`;
  olmayan dosya → 400 `FILE_NOT_FOUND`.
- `target` geçersiz → 400 `TARGET_INVALID`; bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN`.
- 202 `JobEnvelope` (`kind="album"`); aynı gövde + aynı anahtar → 200 replay +
  `X-Idempotent-Replay: true`; farklı gövde aynı anahtar → 409 `IDEMPOTENCY_CONFLICT`.
- `me` → `me` 2 öğeli canlı albüm (küçük video + `.srt`) — CONTRACT §19.1: done;
  tek job, tek `sending`, `count=2`, `message_ids` 2 eleman; Telegram
  `sendMultiMedia` homojenlik kuralı nedeniyle video ve `.srt` ayrı koşularda
  gider: `grouped=false`, `grouped_id=null`, `groups` 2 tek-öğeli koşu;
  `items[0].media_type=="video"`, `items[0].document.has_video_attribute==true`,
  `items[1].media_type=="document"`, `items[1].subtitle==true`,
  `items[1].file_name` `.srt`; `result` alanları (`chat_id`, `topic`, `date`,
  `reply_to`, `reply_to_message_id`, `silent`, `items[]`, `verification`);
  öğe doğrulaması (`index`, `message_id`, `file_name`, `size`, `sha256`, `document`,
  `verification.size_ok`); yeni mesajların `GET /v1/messages?chat=me` listesinde
  bulunması (video mesajı + `.srt` belge mesajı, caption'lar öğe sırasıyla).
- Homojen 2 öğeli albüm (`.srt` + `.srt`): `grouped=true`, `grouped_id` dolu int,
  iki belge aynı medya grubunda; `verification.grouped=true`.
- Tek öğeli albüm (`silent: true` ile): done; `count=1`; `grouped=false`,
  `grouped_id=null`; `verification.count=1`; `silent=true` kabul edilir.
- `reply_to_message_id=999999999` → 202 job `kind="album"` → failed
  `MESSAGE_NOT_FOUND`; failed albüm job retry → yeni `kind="album"` job
  (`idempotency_key="retry:<id>"`, aynı istek) yine failed; mesaj oluşmaz.
- `GET /v1/jobs?kind=album` oluşan albüm job'larını listeler.

Kurallar: yalnız `test` hesabı ve `me` hedefi; gruplara YAZILMAZ; `a` hesabı
kullanılmaz; Telegram'dan silme yoktur. Mesaj oluşturan fixture'lar `run_token`'a
bağlı deterministik idempotency anahtarı kullanır (`album-<token>-two|one|docs`): aynı
`TGAPI_QA_TOKEN` ile tekrar koşuda yeni `me` mesajı oluşturmaz (replay 200).
Yeni `me` mesajları: video+.srt albüm 2 mesaj + tek öğeli albüm 1 mesaj + homojen
2 belgeli albüm 2 mesaj = en fazla 5.
Test dosyaları (`/tmp/tgapi_qa_<token>/...`) `tmp_dir` fixture'ıyla temizlenir.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from qa_helpers import (
    assert_error,
    assert_job_shape,
    assert_ok,
    list_messages,
    unique_id,
    wait_idle,
    wait_job,
)

pytestmark = [pytest.mark.integration]

ACCOUNT = "test"
TARGET = "me"
MISSING_MESSAGE_ID = 999999999
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ALBUM_RESULT_KEYS = (
    "chat_id",
    "topic",
    "date",
    "count",
    "message_ids",
    "grouped",
    "grouped_id",
    "reply_to",
    "reply_to_message_id",
    "silent",
    "items",
    "verification",
)
ALBUM_ITEM_KEYS = (
    "index",
    "message_id",
    "file_name",
    "size",
    "sha256",
    "document",
    "verification",
)


# ---------------------------------------------------------------------------
# Hazırlık fixture'ları
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def album_live(api):
    """`POST /v1/albums` canlı mı? Boş gövde 404 → skip; canlıda 422 beklenir."""
    resp = api.post("/v1/albums", json={})
    if resp.status_code == 404:
        pytest.skip("Albüm ucu (/v1/albums) henüz canlı değil (404)")
    assert resp.status_code == 422, f"album probe beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    return True


@pytest.fixture(autouse=True)
def _ensure_account_idle(api, album_live):
    """Her testten önce hesapta aktif iş kalmadığından emin ol (hesap başına 1 iş kuralı)."""
    wait_idle(api, timeout=90.0)
    yield


@pytest.fixture(scope="session")
def album_media(make_mp4, tmp_dir, run_token) -> dict[str, Any]:
    """`/tmp/tgapi_qa_<token>/` altında 1 sn'lik küçük mp4 + 2 satırlık `.srt` üretir."""
    video = make_mp4(f"album_{run_token}_clip.mp4")
    if video is None:
        pytest.skip("ffmpeg yok; albüm canlı video testi atlandı")
    srt = tmp_dir / f"album_{run_token}.srt"
    srt.write_text(
        "1\n"
        "00:00:00,000 --> 00:00:00,800\n"
        f"TGAPI QA albüm {run_token} — altyazı 1\n"
        "\n"
        "2\n"
        "00:00:00,800 --> 00:00:01,000\n"
        f"TGAPI QA albüm {run_token} — altyazı 2\n",
        encoding="utf-8",
    )
    assert video.is_file() and video.stat().st_size > 0
    assert srt.is_file() and srt.stat().st_size > 0
    return {"video": video, "srt": srt, "token": run_token}


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _album_body(items: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"account": ACCOUNT, "target": TARGET, "items": items}
    body.update(extra)
    return body


def _create_album_job(api, body: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """`POST /v1/albums`: 202 (yeni) veya 200 (idempotent replay) job döndürür."""
    resp = api.post("/v1/albums", json=body)
    job = assert_ok(resp, statuses=(200, 202))
    assert_job_shape(job)
    assert job["kind"] == "album", f"album job.kind: {job.get('kind')!r}"
    assert job["account"] == body.get("account", ACCOUNT), f"album job.account: {job.get('account')!r}"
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
    assert retried["kind"] == "album", f"retry job.kind: {retried.get('kind')!r}"
    return retried


def _assert_iso_datetime(value: Any, field: str) -> None:
    assert isinstance(value, str) and value, f"{field} ISO zaman damgası değil: {value!r}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"{field} saat dilimi bilgisi içermiyor: {value!r}"


def _assert_response_keys(result: Any, label: str = "album") -> None:
    assert isinstance(result, dict), f"{label}: result dict değil: {result!r}"
    for key in ALBUM_RESULT_KEYS:
        assert key in result, f"{label}: result.{key} yok: {sorted(result)}"


def _assert_album_item(
    item: Any,
    *,
    index: int,
    expected_path: Path,
    expected_message_id: int,
    label: str,
) -> dict[str, Any]:
    """CONTRACT §19 `result.items[]` öğesini doğrular; öğeyi döndürür."""
    assert isinstance(item, dict), f"{label}: item dict değil: {item!r}"
    for key in ALBUM_ITEM_KEYS:
        assert key in item, f"{label}: item.{key} yok: {sorted(item)}"
    assert item["index"] == index, f"{label}: item.index {item.get('index')!r} != {index}"
    assert isinstance(item["message_id"], int) and not isinstance(item["message_id"], bool) and item["message_id"] > 0, (
        f"{label}: item.message_id: {item['message_id']!r}"
    )
    assert item["message_id"] == expected_message_id, (
        f"{label}: item.message_id ({item['message_id']!r}) != message_ids[{index}] ({expected_message_id!r})"
    )
    local_size = expected_path.stat().st_size
    assert item["file_name"] == expected_path.name, (
        f"{label}: item.file_name {item.get('file_name')!r} != {expected_path.name!r}"
    )
    assert isinstance(item["size"], int) and not isinstance(item["size"], bool), f"{label}: item.size: {item['size']!r}"
    assert item["size"] == local_size, f"{label}: item.size {item['size']!r} != yerel boyut {local_size}"
    local_sha = hashlib.sha256(expected_path.read_bytes()).hexdigest()
    assert isinstance(item["sha256"], str) and SHA256_RE.match(item["sha256"]), (
        f"{label}: item.sha256 64 haneli hex değil: {item.get('sha256')!r}"
    )
    assert item["sha256"] == local_sha, f"{label}: item.sha256 {item['sha256']!r} != yerel {local_sha!r}"
    doc = item["document"]
    assert isinstance(doc, dict), f"{label}: item.document dict değil: {doc!r}"
    for key in ("id", "size", "mime_type", "name", "has_video_attribute", "has_thumbnail"):
        assert key in doc, f"{label}: item.document.{key} yok: {sorted(doc)}"
    assert doc["id"] not in (None, 0, ""), f"{label}: document.id: {doc['id']!r}"
    assert doc["size"] == local_size, f"{label}: document.size {doc['size']!r} != {local_size}"
    assert isinstance(doc["name"], str) and doc["name"], f"{label}: document.name: {doc['name']!r}"
    assert isinstance(doc["has_video_attribute"], bool), f"{label}: has_video_attribute bool değil: {doc!r}"
    assert isinstance(doc["has_thumbnail"], bool), f"{label}: has_thumbnail bool değil: {doc!r}"
    ver = item["verification"]
    assert isinstance(ver, dict), f"{label}: item.verification dict değil: {ver!r}"
    assert ver.get("size_ok") is True, f"{label}: item.verification.size_ok true olmalı: {ver!r}"
    assert ver.get("remote_size") == local_size, (
        f"{label}: item.verification.remote_size {ver.get('remote_size')!r} != {local_size}"
    )
    return item


def _me_message_by_id(api, message_id: int) -> dict[str, Any]:
    items = list_messages(api, chat="me", account=ACCOUNT, limit=100)
    matches = [m for m in items if int(m["id"]) == int(message_id)]
    assert len(matches) == 1, (
        f"albüm sonucu message_id={message_id} me listesinde tek olarak bulunamadı: "
        f"{[m['id'] for m in items[:15]]!r}"
    )
    return matches[0]


# ---------------------------------------------------------------------------
# Auth + doğrulama + hata kodları (mesaj oluşturmaz)
# ---------------------------------------------------------------------------
def test_album_requires_auth_401(http, album_live):
    """Anahtarsız `POST /v1/albums` → 401 `UNAUTHORIZED` zarfı."""
    resp = http.post(
        "/v1/albums",
        json={"account": ACCOUNT, "target": TARGET, "items": [{"file_path": "/tmp/qa_album_auth.bin"}]},
    )
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


@pytest.mark.parametrize(
    "case_id,body",
    [
        ("items-yok", {"account": ACCOUNT, "target": TARGET}),
        ("items-bos", {"account": ACCOUNT, "target": TARGET, "items": []}),
        (
            "items-11-oge",
            {
                "account": ACCOUNT,
                "target": TARGET,
                "items": [{"file_path": f"/tmp/qa_album_limit_{i}.bin"} for i in range(11)],
            },
        ),
        (
            "oge-file_path-yok",
            {"account": ACCOUNT, "target": TARGET, "items": [{"caption": "x"}]},
        ),
        (
            "oge-file_path-bos",
            {"account": ACCOUNT, "target": TARGET, "items": [{"file_path": ""}]},
        ),
        (
            "topic-0",
            {"account": ACCOUNT, "target": TARGET, "topic": 0, "items": [{"file_path": "/tmp/qa_album_topic.bin"}]},
        ),
        (
            "bilinmeyen-alan",
            {
                "account": ACCOUNT,
                "target": TARGET,
                "items": [{"file_path": "/tmp/qa_album_extra.bin"}],
                "bilinmeyen_alan": "x",
            },
        ),
        (
            "part_size_kb-300",
            {
                "account": ACCOUNT,
                "target": TARGET,
                "part_size_kb": 300,
                "items": [{"file_path": "/tmp/qa_album_part.bin"}],
            },
        ),
        (
            "concurrency-0",
            {
                "account": ACCOUNT,
                "target": TARGET,
                "concurrency": 0,
                "items": [{"file_path": "/tmp/qa_album_conc.bin"}],
            },
        ),
        (
            "dry_run-ek-alan",
            {
                "account": ACCOUNT,
                "target": TARGET,
                "dry_run": True,
                "items": [{"file_path": "/tmp/qa_album_dryrun.bin"}],
            },
        ),
        ("target-yok", {"account": ACCOUNT, "items": [{"file_path": "/tmp/qa_album_target.bin"}]}),
    ],
)
def test_album_validation_422(api, album_live, case_id, body):
    """CONTRACT §19 doğrulama: 422 `VALIDATION_ERROR` (retryable=false); job/mesaj oluşmaz."""
    resp = api.post("/v1/albums", json=body)
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def _assert_no_album_job_with_key(api, key: str) -> None:
    """Eager hata dönen isteklerde job oluşmadığını doğrular (idempotency anahtarıyla arama)."""
    data = assert_ok(api.get("/v1/jobs", params={"kind": "album", "account": ACCOUNT, "limit": 100}))
    items = data.get("items") or []
    found = [j.get("id") for j in items if j.get("idempotency_key") == key]
    assert not found, f"hata dönen albüm isteği için job oluşmuş: {found} (key={key!r})"


def test_album_path_not_allowed_403(api, album_live):
    """İzinli kök dışındaki dosya (`/etc/passwd`) → 403 `PATH_NOT_ALLOWED`; job oluşmaz."""
    key = f"album-path-{unique_id()}"
    resp = api.post(
        "/v1/albums",
        json=_album_body([{"file_path": "/etc/passwd"}], idempotency_key=key),
    )
    assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)
    _assert_no_album_job_with_key(api, key)


def test_album_file_not_found_400(api, album_live, tmp_dir):
    """Olmayan dosya → 400 `FILE_NOT_FOUND`; job oluşmaz."""
    key = f"album-missing-{unique_id()}"
    missing = tmp_dir / f"album_olmayan_{unique_id()}.bin"
    assert not missing.exists()
    resp = api.post(
        "/v1/albums",
        json=_album_body([{"file_path": str(missing)}], idempotency_key=key),
    )
    assert_error(resp, status=(400, 422), codes=("FILE_NOT_FOUND", "VALIDATION_ERROR"), retryable=False)
    _assert_no_album_job_with_key(api, key)


def test_album_target_invalid_400(api, album_live, make_file):
    """Çözülemeyen/geçersiz `target` → 400 `TARGET_INVALID` (retryable=false); job/mesaj yok."""
    path = make_file("album_target_invalid.bin", 512)
    resp = api.post(
        "/v1/albums",
        json=_album_body([{"file_path": str(path)}], target="gecersiz hedef!!"),
    )
    assert_error(resp, status=400, code="TARGET_INVALID", retryable=False)


def test_album_account_unknown_404(api, album_live, make_file):
    """Bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN` (retryable=false); job oluşmaz."""
    path = make_file("album_account_unknown.bin", 512)
    resp = api.post(
        "/v1/albums",
        json=_album_body([{"file_path": str(path)}], account="yok_boyle_hesap_qa"),
    )
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


# ---------------------------------------------------------------------------
# Gerçek albümler: me → me (en fazla 3 yeni me mesajı)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def album_two(api, album_live, album_media, run_token) -> dict[str, Any]:
    """2 öğeli albüm: video (`as:"video"`, caption) + `.srt` (`as` auto, caption "") → `me`."""
    caption = f"TGAPI QA albüm {run_token} — 2 öğe (video + altyazı)"
    body = {
        "account": ACCOUNT,
        "target": TARGET,
        "idempotency_key": f"album-{run_token}-two",
        "items": [
            {"file_path": str(album_media["video"]), "caption": caption, "as": "video"},
            {"file_path": str(album_media["srt"]), "caption": ""},
        ],
    }
    _resp, job = _create_album_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=180)
    return {"job": job, "final": final, "body": body, "caption": caption, "media": album_media}


@pytest.fixture(scope="session")
def album_single(api, album_live, make_file, run_token) -> dict[str, Any]:
    """Tek öğeli albüm (`silent: true`) → `me` (1 yeni mesaj)."""
    path = make_file(f"album_{run_token}_tek.bin", 1024)
    caption = f"TGAPI QA albüm {run_token} — tek öğe (silent)"
    body = {
        "account": ACCOUNT,
        "target": TARGET,
        "silent": True,
        "idempotency_key": f"album-{run_token}-one",
        "items": [{"file_path": str(path), "caption": caption}],
    }
    _resp, job = _create_album_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=120)
    return {"job": job, "final": final, "body": body, "caption": caption, "path": path}


@pytest.fixture(scope="session")
def album_docs_two(api, album_live, album_media, tmp_dir, run_token) -> dict[str, Any]:
    """Homojen 2 öğeli albüm: iki `.srt` belgesi aynı medya grubunda → `me` (2 yeni mesaj)."""
    first = album_media["srt"]
    second = tmp_dir / f"album_{run_token}_2.srt"
    second.write_text(
        "1\n"
        "00:00:00,000 --> 00:00:01,000\n"
        f"TGAPI QA albüm {run_token} — ikinci altyazı\n",
        encoding="utf-8",
    )
    caption = f"TGAPI QA albüm {run_token} — homojen 2 belge"
    body = {
        "account": ACCOUNT,
        "target": TARGET,
        "idempotency_key": f"album-{run_token}-docs",
        "items": [
            {"file_path": str(first), "caption": caption},
            {"file_path": str(second), "caption": ""},
        ],
    }
    _resp, job = _create_album_job(api, body)
    job = _retry_if_failed(api, job)
    final = wait_job(api, job["id"], timeout=180)
    return {
        "job": job,
        "final": final,
        "body": body,
        "caption": caption,
        "paths": [first, second],
    }


def test_album_two_items_video_and_srt_me(api, album_two, album_media):
    """Video + `.srt` tek job (§19.1): done; iki ayrı koşu (`grouped=false`); iki mesaj listede."""
    job = album_two["job"]
    final = album_two["final"]
    assert final.get("status") == "done", (
        f"2 öğeli albüm done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "album", f"album job.kind: {final.get('kind')!r}"
    assert final.get("error") is None, f"done job'da error null olmalı: {final.get('error')!r}"
    result = final.get("result")
    _assert_response_keys(result)

    assert result["count"] == 2, f"count: {result['count']!r}"
    message_ids = result["message_ids"]
    assert isinstance(message_ids, list) and len(message_ids) == 2, f"message_ids: {message_ids!r}"
    for mid in message_ids:
        assert isinstance(mid, int) and not isinstance(mid, bool) and mid > 0, f"message_ids öğesi: {mid!r}"
    assert len(set(message_ids)) == 2, f"message_ids benzersiz değil: {message_ids!r}"

    assert isinstance(result["chat_id"], int) and not isinstance(result["chat_id"], bool), (
        f"result.chat_id: {result['chat_id']!r}"
    )
    assert result["topic"] is None, f"me hedefinde result.topic null olmalı: {result['topic']!r}"
    _assert_iso_datetime(result["date"], "result.date")
    assert result["reply_to"] is None, f"yanıtsız albümde result.reply_to null olmalı: {result['reply_to']!r}"
    assert result["reply_to_message_id"] is None, (
        f"yanıtsız albümde result.reply_to_message_id null olmalı: {result['reply_to_message_id']!r}"
    )
    assert result["silent"] is False, f"silent=false beklendi: {result['silent']!r}"
    assert result["grouped"] is False, (
        f"video + .srt karışık albümde grouped=false olmalı (§19.1): {result['grouped']!r}"
    )
    assert result["grouped_id"] is None, (
        f"video + .srt karışık albümde grouped_id null olmalı (§19.1): {result['grouped_id']!r}"
    )

    items = result["items"]
    assert isinstance(items, list) and len(items) == 2, f"items: {items!r}"
    assert [it.get("index") for it in items] == [0, 1], f"items index sırası: {[it.get('index') for it in items]!r}"
    assert [it.get("message_id") for it in items] == message_ids, (
        f"items.message_id sırası message_ids ile aynı olmalı: {[it.get('message_id') for it in items]!r} != {message_ids!r}"
    )

    video_path: Path = album_media["video"]
    srt_path: Path = album_media["srt"]
    video_item = _assert_album_item(
        items[0], index=0, expected_path=video_path, expected_message_id=message_ids[0], label="video(0)"
    )
    assert video_item["file_name"].endswith(".mp4"), f"video file_name: {video_item['file_name']!r}"
    assert video_item["document"].get("has_video_attribute") is True, (
        f"as='video' video attribute beklenirken false: {video_item['document']!r}"
    )
    srt_item = _assert_album_item(
        items[1], index=1, expected_path=srt_path, expected_message_id=message_ids[1], label="srt(1)"
    )
    assert srt_item["file_name"].endswith(".srt"), f".srt file_name: {srt_item['file_name']!r}"
    assert srt_item["document"].get("has_video_attribute") is False, (
        f".srt auto'da doküman (video attribute yok) olmalı: {srt_item['document']!r}"
    )
    # §19.1 ek alanları: media_type, subtitle, grouped_id
    assert video_item.get("media_type") == "video", f"video media_type: {video_item.get('media_type')!r}"
    assert srt_item.get("media_type") == "document", f".srt media_type: {srt_item.get('media_type')!r}"
    assert srt_item.get("subtitle") is True, f".srt subtitle true olmalı: {srt_item.get('subtitle')!r}"
    assert video_item.get("subtitle") is False, f"mp4 subtitle false olmalı: {video_item.get('subtitle')!r}"
    assert video_item.get("grouped_id") is None, (
        f"ayrı koşudaki video öğesinde grouped_id null olmalı: {video_item.get('grouped_id')!r}"
    )
    assert srt_item.get("grouped_id") is None, (
        f"ayrı koşudaki .srt öğesinde grouped_id null olmalı: {srt_item.get('grouped_id')!r}"
    )
    # §19.1: video + .srt → 2 tek-öğeli koşu (groups)
    groups = result.get("groups")
    assert isinstance(groups, list) and len(groups) == 2, f"result.groups 2 koşu olmalı: {groups!r}"
    for idx, grp in enumerate(groups):
        assert isinstance(grp, dict), f"groups[{idx}] dict değil: {grp!r}"
        assert grp.get("indexes") == [idx], f"groups[{idx}].indexes: {grp.get('indexes')!r}"
        assert grp.get("message_ids") == [message_ids[idx]], (
            f"groups[{idx}].message_ids: {grp.get('message_ids')!r} != {[message_ids[idx]]!r}"
        )
        assert grp.get("grouped_id") is None, f"groups[{idx}].grouped_id null olmalı: {grp.get('grouped_id')!r}"
        assert grp.get("grouped") is False, f"groups[{idx}].grouped false olmalı: {grp.get('grouped')!r}"

    ver = result["verification"]
    assert isinstance(ver, dict), f"verification dict değil: {ver!r}"
    assert ver.get("count") == 2, f"verification.count: {ver.get('count')!r}"
    assert ver.get("all_size_ok") is True, f"verification.all_size_ok: {ver.get('all_size_ok')!r}"
    assert ver.get("grouped") is False, f"verification.grouped false olmalı: {ver.get('grouped')!r}"

    # GET /v1/jobs/{id}: aynı sonuç
    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done", f"GET job status: {live.get('status')!r}"
    assert live.get("result") == result, "GET /v1/jobs/{id} result, wait sonucuyla aynı olmalı"

    # GET /v1/messages?chat=me: iki yeni mesaj var; caption'lar ve dokümanlar doğru
    video_msg = _me_message_by_id(api, message_ids[0])
    srt_msg = _me_message_by_id(api, message_ids[1])
    assert (video_msg.get("text") or "") == album_two["caption"], (
        f"video caption mesajda aynı değil: {video_msg.get('text')!r}"
    )
    assert (srt_msg.get("text") or "") == "", f".srt caption boş olmalı: {srt_msg.get('text')!r}"

    video_media = video_msg.get("media") if isinstance(video_msg.get("media"), dict) else {}
    video_doc = video_media.get("document")
    assert isinstance(video_doc, dict), f"video mesajında document yok: {video_msg.get('media')!r}"
    assert video_doc.get("size") == video_path.stat().st_size, (
        f"video mesaj document.size: {video_doc.get('size')!r} != {video_path.stat().st_size}"
    )
    assert video_doc.get("has_video_attribute") is True, f"video mesaj document: {video_doc!r}"
    assert video_media.get("type") == "video", f"video mesajı media.type: {video_media!r}"

    srt_media = srt_msg.get("media") if isinstance(srt_msg.get("media"), dict) else {}
    srt_doc = srt_media.get("document")
    assert isinstance(srt_doc, dict), f".srt mesajında document yok: {srt_msg.get('media')!r}"
    assert srt_doc.get("size") == srt_path.stat().st_size, (
        f".srt mesaj document.size: {srt_doc.get('size')!r} != {srt_path.stat().st_size}"
    )
    assert str(srt_doc.get("name") or "").endswith(".srt"), f".srt mesaj document.name: {srt_doc!r}"
    assert srt_media.get("type") == "document", f".srt mesajı media.type document olmalı: {srt_media!r}"


def test_album_two_homogeneous_docs_grouped_me(api, album_docs_two):
    """Homojen 2 öğeli albüm (`.srt` + `.srt`): tek `sendMultiMedia` grubu; grouped=true."""
    job = album_docs_two["job"]
    final = album_docs_two["final"]
    assert final.get("status") == "done", (
        f"2 belgeli homojen albüm done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "album"
    assert final.get("error") is None, f"done job'da error null olmalı: {final.get('error')!r}"
    result = final.get("result")
    _assert_response_keys(result)

    assert result["count"] == 2, f"count: {result['count']!r}"
    message_ids = result["message_ids"]
    assert isinstance(message_ids, list) and len(message_ids) == 2, f"message_ids: {message_ids!r}"
    assert len(set(message_ids)) == 2, f"message_ids benzersiz değil: {message_ids!r}"
    for mid in message_ids:
        assert isinstance(mid, int) and not isinstance(mid, bool) and mid > 0, f"message_ids öğesi: {mid!r}"
    assert isinstance(result["chat_id"], int) and not isinstance(result["chat_id"], bool)
    assert result["topic"] is None
    _assert_iso_datetime(result["date"], "result.date")
    assert result["reply_to"] is None
    assert result["reply_to_message_id"] is None
    assert result["silent"] is False
    assert result["grouped"] is True, (
        f"homojen 2 belgeli albümde grouped=true olmalı: {result['grouped']!r} (grup: {result.get('groups')!r})"
    )
    grouped_id = result["grouped_id"]
    assert isinstance(grouped_id, int) and not isinstance(grouped_id, bool) and grouped_id > 0, (
        f"grouped=true iken grouped_id dolu int olmalı: {grouped_id!r}"
    )

    items = result["items"]
    assert isinstance(items, list) and len(items) == 2, f"items: {items!r}"
    assert [it.get("index") for it in items] == [0, 1]
    assert [it.get("message_id") for it in items] == message_ids
    paths = album_docs_two["paths"]
    for idx in (0, 1):
        item = _assert_album_item(
            items[idx], index=idx, expected_path=paths[idx], expected_message_id=message_ids[idx], label=f"belge({idx})"
        )
        assert item["file_name"].endswith(".srt"), f"belge({idx}) file_name: {item['file_name']!r}"
        assert item["document"].get("has_video_attribute") is False, (
            f"belge({idx}) video attribute olmamalı: {item['document']!r}"
        )
        assert item.get("media_type") == "document", f"belge({idx}) media_type: {item.get('media_type')!r}"
        assert item.get("subtitle") is True, f"belge({idx}) subtitle true olmalı: {item.get('subtitle')!r}"
        assert item.get("grouped_id") == grouped_id, (
            f"belge({idx}): item.grouped_id {item.get('grouped_id')!r} != result.grouped_id {grouped_id!r}"
        )
    groups = result.get("groups")
    assert isinstance(groups, list) and len(groups) == 1, f"homojen albümde tek grup beklenir: {groups!r}"
    assert groups[0].get("indexes") == [0, 1], f"grup indexes: {groups[0]!r}"
    assert groups[0].get("message_ids") == message_ids, f"grup message_ids: {groups[0]!r}"
    assert groups[0].get("grouped_id") == grouped_id, f"grup grouped_id: {groups[0]!r}"
    assert groups[0].get("grouped") is True, f"grup grouped: {groups[0]!r}"

    ver = result["verification"]
    assert isinstance(ver, dict)
    assert ver.get("count") == 2, f"verification.count: {ver.get('count')!r}"
    assert ver.get("all_size_ok") is True, f"verification.all_size_ok: {ver.get('all_size_ok')!r}"
    assert ver.get("grouped") is True, f"verification.grouped: {ver.get('grouped')!r}"

    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done" and live.get("result") == result

    first_msg = _me_message_by_id(api, message_ids[0])
    second_msg = _me_message_by_id(api, message_ids[1])
    assert (first_msg.get("text") or "") == album_docs_two["caption"], (
        f"belge 1 caption: {first_msg.get('text')!r}"
    )
    assert (second_msg.get("text") or "") == "", f"belge 2 caption boş olmalı: {second_msg.get('text')!r}"
    for idx, msg in enumerate((first_msg, second_msg)):
        media = msg.get("media") if isinstance(msg.get("media"), dict) else {}
        doc = media.get("document")
        assert isinstance(doc, dict), f"belge({idx}) mesajında document yok: {msg.get('media')!r}"
        assert doc.get("size") == paths[idx].stat().st_size, (
            f"belge({idx}) mesaj document.size: {doc.get('size')!r} != {paths[idx].stat().st_size}"
        )
        assert str(doc.get("name") or "").endswith(".srt"), f"belge({idx}) document.name: {doc!r}"
        assert media.get("type") == "document", f"belge({idx}) media.type document olmalı: {media!r}"


def test_album_single_item_and_silent_me(api, album_single):
    """Tek öğeli albüm + `silent: true`: done; count=1; verification.count=1; `grouped` esnek."""
    job = album_single["job"]
    final = album_single["final"]
    assert final.get("status") == "done", (
        f"tek öğeli albüm done olmadı: status={final.get('status')!r} error={final.get('error')!r}"
    )
    assert final.get("kind") == "album"
    result = final.get("result")
    _assert_response_keys(result)

    assert result["count"] == 1, f"count: {result['count']!r}"
    message_ids = result["message_ids"]
    assert isinstance(message_ids, list) and len(message_ids) == 1, f"message_ids: {message_ids!r}"
    assert isinstance(message_ids[0], int) and not isinstance(message_ids[0], bool) and message_ids[0] > 0
    assert isinstance(result["chat_id"], int) and not isinstance(result["chat_id"], bool)
    assert result["topic"] is None
    _assert_iso_datetime(result["date"], "result.date")
    assert result["reply_to"] is None
    assert result["reply_to_message_id"] is None
    assert result["silent"] is True, f"silent=true beklendi: {result['silent']!r}"
    # §19.1: tek öğeli albüm grubu yok → grouped=false, grouped_id=null.
    assert result["grouped"] is False, f"tek öğeli albümde grouped=false olmalı: {result['grouped']!r}"
    assert result["grouped_id"] is None, f"tek öğeli albümde grouped_id null olmalı: {result['grouped_id']!r}"

    items = result["items"]
    assert isinstance(items, list) and len(items) == 1, f"items: {items!r}"
    item = _assert_album_item(
        items[0], index=0, expected_path=album_single["path"], expected_message_id=message_ids[0], label="tek(0)"
    )
    assert item["file_name"] == album_single["path"].name
    assert item.get("media_type") == "document", f"tek öğe media_type: {item.get('media_type')!r}"
    assert item.get("subtitle") is False, f".bin subtitle false olmalı: {item.get('subtitle')!r}"
    assert item.get("grouped_id") is None, f"tek öğede grouped_id null olmalı: {item.get('grouped_id')!r}"
    single_groups = result.get("groups")
    assert isinstance(single_groups, list) and len(single_groups) == 1, (
        f"tek öğeli albümde groups tek koşu olmalı: {single_groups!r}"
    )
    assert single_groups[0].get("message_ids") == [message_ids[0]]
    assert single_groups[0].get("grouped_id") is None and single_groups[0].get("grouped") is False, (
        f"tek öğeli koşu grouped=false/grouped_id=null olmalı: {single_groups[0]!r}"
    )

    ver = result["verification"]
    assert isinstance(ver, dict)
    assert ver.get("count") == 1, f"verification.count: {ver.get('count')!r}"
    assert ver.get("all_size_ok") is True, f"verification.all_size_ok: {ver.get('all_size_ok')!r}"
    assert ver.get("grouped") is False, f"verification.grouped false olmalı: {ver.get('grouped')!r}"

    live = assert_ok(api.get(f"/v1/jobs/{job['id']}"))
    assert live.get("status") == "done" and live.get("result") == result

    msg = _me_message_by_id(api, message_ids[0])
    assert (msg.get("text") or "") == album_single["caption"], f"tek öğe caption: {msg.get('text')!r}"
    media = msg.get("media") if isinstance(msg.get("media"), dict) else {}
    doc = media.get("document")
    assert isinstance(doc, dict), f"tek öğe mesajında document yok: {msg.get('media')!r}"
    assert doc.get("size") == album_single["path"].stat().st_size


# ---------------------------------------------------------------------------
# Hata: reply hedefi yok + retry
# ---------------------------------------------------------------------------
def test_album_reply_to_missing_message_job_failed(api, album_live, make_file):
    """`reply_to_message_id=999999999` → 202 job `kind=album` → failed `MESSAGE_NOT_FOUND`; mesaj yok."""
    path = make_file("album_reply_yok.bin", 512)
    resp = api.post(
        "/v1/albums",
        json=_album_body([{"file_path": str(path)}], reply_to_message_id=MISSING_MESSAGE_ID),
    )
    job = assert_ok(resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "album", f"album job.kind: {job.get('kind')!r}"
    assert job["account"] == ACCOUNT
    assert job["idempotency_key"] is None
    assert job["status"] in ("queued", "running", "failed"), f"ilk job.status: {job.get('status')!r}"
    final = wait_job(api, job["id"], timeout=120)
    assert final.get("status") == "failed", (
        f"olmayan reply hedefli albüm failed olmalı: status={final.get('status')!r} result={final.get('result')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict), f"MESSAGE_NOT_FOUND error: {err!r}"
    assert err.get("code") == "MESSAGE_NOT_FOUND", f"error.code: {err.get('code')!r}"
    assert err.get("retryable") is False, f"MESSAGE_NOT_FOUND retryable=false olmalı: {err!r}"
    assert final.get("result") is None, f"failed job'da result null olmalı: {final.get('result')!r}"


def test_album_failed_job_retry(api, album_live, make_file):
    """Failed albüm job retry → yeni `kind=album` job (`idempotency_key=retry:<id>`, aynı istek); yine failed."""
    path = make_file("album_retry_fail.bin", 512)
    job = assert_ok(
        api.post(
            "/v1/albums",
            json=_album_body([{"file_path": str(path)}], reply_to_message_id=MISSING_MESSAGE_ID),
        ),
        statuses=(202,),
    )
    assert job["kind"] == "album"
    failed = wait_job(api, job["id"], timeout=120)
    assert failed.get("status") == "failed", f"reply hedefi yok job'ı failed olmalı: {failed.get('status')!r}"
    err = failed.get("error")
    assert isinstance(err, dict) and err.get("code") == "MESSAGE_NOT_FOUND", f"error: {err!r}"

    retry_resp = api.post(f"/v1/jobs/{job['id']}/retry")
    retried_job = assert_ok(retry_resp, statuses=(202,))
    assert_job_shape(retried_job)
    assert retried_job["id"] != job["id"], "retry aynı job ID'sini döndürdü"
    assert retried_job["kind"] == "album", f"retry job.kind: {retried_job.get('kind')!r}"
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
    retried = wait_job(api, retried_job["id"], timeout=120)
    assert retried.get("status") == "failed", (
        f"reply hedefi olmayan retry job'ı failed olmalı: status={retried.get('status')!r}"
    )
    rerr = retried.get("error")
    assert isinstance(rerr, dict) and rerr.get("code") == "MESSAGE_NOT_FOUND", f"retry error: {rerr!r}"
    assert rerr.get("retryable") is False
    assert retried.get("result") is None, f"failed retry job'da result null olmalı: {retried.get('result')!r}"


# ---------------------------------------------------------------------------
# Idempotency + jobs filtresi
# ---------------------------------------------------------------------------
def test_album_idempotency_replay_and_conflict(api, album_live, make_file):
    """Aynı anahtar + aynı gövde → 200 replay + `X-Idempotent-Replay: true`; farklı gövde → 409.

    `reply_to_message_id=999999999`: job failed olur, yeni `me` mesajı oluşmaz.
    """
    path = make_file("album_idem.bin", 512)
    key = f"album-idem-{unique_id()}"
    base = _album_body(
        [{"file_path": str(path), "caption": "TGAPI QA albüm idem"}],
        reply_to_message_id=MISSING_MESSAGE_ID,
        idempotency_key=key,
    )
    first_resp = api.post("/v1/albums", json=base)
    job = assert_ok(first_resp, statuses=(202,))
    assert_job_shape(job)
    assert job["kind"] == "album", f"idempotent album kind: {job.get('kind')!r}"
    assert job["idempotency_key"] == key, f"job.idempotency_key: {job.get('idempotency_key')!r}"

    replay_resp = api.post("/v1/albums", json=base)
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay.get("id") == job["id"], f"replay farklı job döndürdü: {replay.get('id')!r} != {job['id']!r}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )
    assert replay.get("kind") == "album" and replay.get("idempotency_key") == key

    conflict_resp = api.post("/v1/albums", json={**base, "silent": True})
    assert_error(conflict_resp, status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)

    final = wait_job(api, job["id"], timeout=120)
    assert final.get("status") == "failed", (
        f"olmayan reply hedefli idempotent albüm failed olmalı: status={final.get('status')!r}"
    )
    err = final.get("error")
    assert isinstance(err, dict) and err.get("code") == "MESSAGE_NOT_FOUND", f"error: {err!r}"
    assert err.get("retryable") is False
    assert final.get("result") is None


def test_album_jobs_kind_filter(api, album_two):
    """`GET /v1/jobs?kind=album` yalnız albüm job'larını döner; oluşan albüm job'ı listede (done)."""
    job_id = str(album_two["job"]["id"])
    all_album = assert_ok(api.get("/v1/jobs", params={"kind": "album", "account": ACCOUNT, "limit": 100}))
    items = all_album.get("items")
    assert isinstance(items, list) and items, f"kind=album listesi boş: {all_album!r}"
    assert isinstance(all_album.get("count"), int) and all_album["count"] >= len(items)
    assert all(j.get("kind") == "album" for j in items), (
        f"kind=album filtresi karışık: {sorted({j.get('kind') for j in items})}"
    )
    assert job_id in [j["id"] for j in items], f"albüm job'ı ({job_id}) kind=album listesinde yok"
    done_album = assert_ok(
        api.get("/v1/jobs", params={"kind": "album", "status": "done", "account": ACCOUNT, "limit": 100})
    )
    done_items = done_album.get("items")
    assert isinstance(done_items, list) and done_items, f"kind=album&status=done listesi boş: {done_album!r}"
    assert all(j.get("kind") == "album" and j.get("status") == "done" for j in done_items), (
        f"kind=album&status=done filtresi karışık: "
        f"{[(j.get('kind'), j.get('status')) for j in done_items[:10]]!r}"
    )
    assert job_id in [j["id"] for j in done_items], f"albüm job'ı ({job_id}) done listesinde yok"
    mine = [j for j in done_items if j["id"] == job_id][0]
    assert (mine.get("result") or {}).get("message_ids") == (album_two["final"].get("result") or {}).get("message_ids")
