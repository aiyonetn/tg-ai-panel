"""Canlı API: mesaj göndermeyen erken hata/guard regresyon testleri.

Kapsam (hepsi doğrulama veya gönderim öncesi erken hata; Telegram'a mesaj gitmez):
1. `POST /v1/messages` `reply_to_message_id=999999999999` (32-bit dışı) → job `failed`,
   `MESSAGE_NOT_FOUND` (404 sözleşmesi; `retryable=false`), `me`'ye mesaj gitmez.
2. `POST /v1/uploads` `as=video` + `.srt` → senkron 400 `VIDEO_METADATA_FAILED`
   (job oluşmaz), mesaj gitmez.
3. `POST /v1/uploads` sparse dosya + `part_size_kb=128` ile `max_parts` aşımı →
   400 `FILE_TOO_LARGE` (`part_count`, `max_parts`, `part_size_kb` details).
"""
from __future__ import annotations

import pytest

from qa_helpers import (
    assert_error,
    assert_job_shape,
    assert_ok,
    messages_containing,
    new_messages_since,
    snapshot_messages,
    wait_job,
)

pytestmark = [pytest.mark.integration]

ACCOUNT = "test"
TARGET = "me"
KIB = 1024
REPLY_ID_OUT_OF_RANGE = 999_999_999_999


def test_send_message_reply_id_out_of_32bit_range_job_failed(api, run_token):
    """32-bit dışı `reply_to_message_id` → job failed `MESSAGE_NOT_FOUND`, mesaj yok."""
    token = f"TGAPI GUARD {run_token} bad-reply-range"
    max_before, _ = snapshot_messages(api, chat=TARGET, account=ACCOUNT)
    resp = api.post(
        "/v1/messages",
        json={
            "account": ACCOUNT,
            "target": TARGET,
            "text": token,
            "reply_to_message_id": REPLY_ID_OUT_OF_RANGE,
        },
    )
    job = assert_ok(resp, statuses=(202,))
    assert_job_shape(job)
    assert job.get("kind") == "send_message", f"job.kind: {job.get('kind')!r}"
    assert job.get("request", {}).get("reply_to_message_id") == REPLY_ID_OUT_OF_RANGE, (
        f"job.request.reply_to_message_id: {job.get('request', {}).get('reply_to_message_id')!r}"
    )
    final = wait_job(api, job["id"], timeout=60)
    assert_job_shape(final)
    assert final.get("status") == "failed", (
        f"32-bit dışı reply job'ı failed olmalı: {final.get('status')} error={final.get('error')!r} "
        f"result={final.get('result')!r}"
    )
    assert final.get("result") is None, f"failed job'da result null olmalı: {final.get('result')!r}"
    err = final.get("error")
    assert isinstance(err, dict), f"failed job error dict değil: {err!r}"
    assert err.get("code") == "MESSAGE_NOT_FOUND", f"error.code: {err.get('code')!r} ({err!r})"
    assert err.get("retryable") is False, f"MESSAGE_NOT_FOUND retryable=false olmalı: {err!r}"
    assert isinstance(err.get("message"), str) and err["message"], f"error.message yok: {err!r}"

    new = new_messages_since(api, max_before, chat=TARGET, account=ACCOUNT)
    assert not messages_containing(new, token), (
        f"MESSAGE_NOT_FOUND olmasına rağmen mesaj oluştu: {[m.get('id') for m in new]}"
    )


def test_upload_srt_as_video_rejected(api, make_file, run_token):
    """`.srt` + `as=video` → senkron 400 `VIDEO_METADATA_FAILED` (job yok), mesaj yok."""
    token = f"TGAPI GUARD {run_token} srt-video"
    max_before, _ = snapshot_messages(api, chat=TARGET, account=ACCOUNT)
    srt = make_file(
        f"altyazi_{run_token}.srt",
        512,
        content=(
            b"1\n00:00:01,000 --> 00:00:02,000\nTGAPI GUARD altyazi\n\n"
            b"2\n00:00:03,000 --> 00:00:04,000\nikinci satir\n"
        ),
    )
    resp = api.post(
        "/v1/uploads",
        json={
            "account": ACCOUNT,
            "file_path": str(srt),
            "target": TARGET,
            "dry_run": False,
            "caption": token,
            "as": "video",
        },
    )
    assert_error(resp, status=400, code="VIDEO_METADATA_FAILED", retryable=False)

    new = new_messages_since(api, max_before, chat=TARGET, account=ACCOUNT)
    assert not messages_containing(new, token), (
        f"VIDEO_METADATA_FAILED olmasına rağmen mesaj oluştu: {[m.get('id') for m in new]}"
    )


def test_upload_sparse_max_parts_exceeded_part_size_128kb(api, make_sparse_file, run_token):
    """Sparse dosya + `part_size_kb=128` ile `max_parts` aşımı → 400 `FILE_TOO_LARGE`."""
    profile = assert_ok(api.get(f"/v1/accounts/{ACCOUNT}"))
    max_parts = int(profile["max_parts"])
    part_size_kb = 128
    part_size = part_size_kb * KIB
    part_count = max_parts + 1
    size = part_count * part_size
    assert max_parts in (4000, 8000), f"beklenmeyen max_parts: {max_parts!r}"
    path = make_sparse_file(f"guard_too_big_{run_token}.bin", size)
    try:
        resp = api.post(
            "/v1/uploads",
            json={
                "account": ACCOUNT,
                "file_path": str(path),
                "dry_run": True,
                "part_size_kb": part_size_kb,
            },
        )
        body = assert_error(resp, status=400, code="FILE_TOO_LARGE", retryable=False)
        err = body["error"]
        details = err.get("details") or {}
        assert details.get("part_count") == part_count, f"details.part_count: {details!r} != {part_count}"
        assert details.get("max_parts") == max_parts, f"details.max_parts: {details!r} != {max_parts}"
        assert details.get("part_size_kb") == part_size_kb, f"details.part_size_kb: {details!r} != {part_size_kb}"
        msg_text = str(err.get("message") or "")
        assert str(part_count) in msg_text and str(max_parts) in msg_text, (
            f"FILE_TOO_LARGE mesajı part sayılarını içermiyor: {msg_text!r}"
        )
        assert "non-premium" in msg_text or "premium" in msg_text, (
            f"FILE_TOO_LARGE mesajı hesap tipini içermiyor: {msg_text!r}"
        )
    finally:
        path.unlink(missing_ok=True)
